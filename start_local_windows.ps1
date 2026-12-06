# EMS production start on this Windows PC (LAN + auto sync)
# Usage:
#   Set-ExecutionPolicy -Scope Process Bypass -Force
#   .\start_local_windows.ps1 -Force
#
# Open: http://127.0.0.1:8888  or  EMS_PUBLIC_URL in env\local.env
# Current plant LAN example: http://192.168.110.236:8888
# Do NOT use old plant IP 192.168.2.168 unless this PC really owns it.
param(
    [switch]$Force,
    [switch]$WithFrontendDev,
    # Rollback: force SQLite. Default uses Postgres via .env.postgres
    [switch]$Sqlite
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Test-Path "C:\EMS\backend\main.py") {
    $RepoRoot = "C:\EMS"
}
$Backend = Join-Path $RepoRoot "backend"
$Frontend = Join-Path $RepoRoot "frontend"
$VenvUvicorn = Join-Path $Backend ".venv\Scripts\uvicorn.exe"
$Log = Join-Path $env:TEMP "ems-local-uvicorn.log"
$Port = 8888
$BindHost = "0.0.0.0"

function Get-EmsLanIp {
    try {
        $addrs = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object {
                $_.IPAddress -and
                $_.IPAddress -notlike '127.*' -and
                $_.IPAddress -notlike '169.254.*' -and
                $_.PrefixOrigin -ne 'WellKnown'
            } |
            Sort-Object -Property @{Expression = {
                if ($_.IPAddress -like '192.168.*') { 0 } elseif ($_.IPAddress -like '10.*') { 1 } else { 2 }
            }} )
        if ($addrs.Count -gt 0) { return $addrs[0].IPAddress }
    } catch { }
    return "127.0.0.1"
}

$LanIp = Get-EmsLanIp
$PublicUrl = "http://${LanIp}:$Port"

if (-not (Test-Path $VenvUvicorn)) {
    throw "Missing venv: $VenvUvicorn"
}

# Production-like: enable scheduled sync (SRM/warehouse/AOI/ICT/...)
Remove-Item Env:EMS_DEV_MODE -ErrorAction SilentlyContinue
$env:EMS_SKIP_STARTUP_AUDIT = "1"
$env:EMS_SYNC_WARMUP_SEC = "120"
# Sprint-4：API 不跑重同步；另开 sync worker
$env:EMS_SYNC_IN_API = "0"
Remove-Item Env:EMS_SYNC_WORKER -ErrorAction SilentlyContinue
$env:EMS_PUBLIC_URL = $PublicUrl

function Import-DotEnvFile([string]$Path, [switch]$Overwrite) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    Get-Content -LiteralPath $Path -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { return }
        $i = $line.IndexOf("=")
        $k = $line.Substring(0, $i).Trim()
        $v = $line.Substring($i + 1).Trim().Trim('"').Trim("'")
        if (-not $k) { return }
        $cur = [Environment]::GetEnvironmentVariable($k, "Process")
        if ($Overwrite -or [string]::IsNullOrEmpty($cur)) {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
}

# Load env\local.env into process.
# Force-refresh path keys so old Z: values in the shell cannot stick.
$pathKeys = @(
    'EMS_SHARE_ROOT','WAREHOUSE_SHARE_PATH','ENGINEERING_SHARE_BASE','HR_ROSTER_PATH',
    'SUBSTITUTION_FILE_PATH','PROCESS_DETAIL_FILE_PATH','LASER_PRINT_REGISTER_PATH',
    'LASER_IMPORT_DEFAULT_PATH','EMS_PUBLIC_URL','EMS_ROLE'
)
$localEnv = Join-Path $RepoRoot "env\local.env"
if (Test-Path $localEnv) {
    Get-Content -LiteralPath $localEnv -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { return }
        $i = $line.IndexOf("=")
        $k = $line.Substring(0, $i).Trim()
        $v = $line.Substring($i + 1).Trim().Trim('"').Trim("'")
        if (-not $k) { return }
        $cur = [Environment]::GetEnvironmentVariable($k, "Process")
        if (($pathKeys -contains $k) -or [string]::IsNullOrEmpty($cur)) {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
}

# DB: default Postgres (.env.postgres); -Sqlite rolls back to ems.db
$PgEnvFile = Join-Path $Backend ".env.postgres"
if ($Sqlite) {
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
    $env:EMS_USE_SQLITE = "1"
    $env:EMS_ALLOW_DEV_DB = "1"
    $env:EMS_DB = "ems.db"
    Write-Host "数据库模式: SQLite (ems.db) [rollback]"
} elseif (Test-Path -LiteralPath $PgEnvFile) {
    Import-DotEnvFile $PgEnvFile -Overwrite
    Remove-Item Env:EMS_USE_SQLITE -ErrorAction SilentlyContinue
    Remove-Item Env:EMS_DB -ErrorAction SilentlyContinue
    Remove-Item Env:EMS_ALLOW_DEV_DB -ErrorAction SilentlyContinue
    $pgLabel = "{0}:{1}/{2}" -f $env:EMS_PG_HOST, $env:EMS_PG_PORT, $env:EMS_PG_DB
    Write-Host ("数据库模式: Postgres ({0})" -f $pgLabel)
} else {
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
    $env:EMS_USE_SQLITE = "1"
    $env:EMS_ALLOW_DEV_DB = "1"
    $env:EMS_DB = "ems.db"
    Write-Host "WARNING: missing .env.postgres, fallback SQLite"
}

# Prefer EMS_PUBLIC_URL from local.env; never keep stale old-plant IP
if ($env:EMS_PUBLIC_URL) {
    $PublicUrl = $env:EMS_PUBLIC_URL.TrimEnd('/')
    try {
        $u = [Uri]$PublicUrl
        if ($u.Host -and $u.Host -ne '127.0.0.1' -and $u.Host -ne 'localhost') {
            $LanIp = $u.Host
        }
        if ($u.Port -gt 0) { $Port = $u.Port }
    } catch { }
}
if ($PublicUrl -match '192\.168\.2\.168') {
    $LanIp = Get-EmsLanIp
    $PublicUrl = "http://${LanIp}:$Port"
    $env:EMS_PUBLIC_URL = $PublicUrl
    Write-Host "WARNING: ignored old-plant IP 192.168.2.168; using $PublicUrl"
}

function Get-Listeners([int]$p) {
    @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
}

# 业务 API 8897；AOI 8891（与 restart_api_only / 现场一致）；产线 shop 8892
$ApiPort = 8897
$AoiPort = 8891
$ShopPort = 8892
$UpstreamsFile = Join-Path $Backend "runtime\ems_upstreams.json"

function Write-EmsUpstreamsFile {
    $rt = Split-Path -Parent $UpstreamsFile
    New-Item -ItemType Directory -Force -Path $rt | Out-Null
    $payload = (@{
        api = "http://127.0.0.1:$ApiPort"
        aoi = "http://127.0.0.1:$AoiPort"
        shop = "http://127.0.0.1:$ShopPort"
        updated_at = (Get-Date).ToString("s")
    } | ConvertTo-Json -Compress)
    # 无 BOM，避免网关读 upstreams 失败回落到默认 8896
    [System.IO.File]::WriteAllText($UpstreamsFile, $payload, (New-Object System.Text.UTF8Encoding $false))
    Write-Host "Wrote $UpstreamsFile"
}

function Stop-EmsBackendProcesses {
    # Kill gateway / API / AOI / shop / sync leftovers
    foreach ($p in @(8000, $Port, $ApiPort, $AoiPort, $ShopPort, 8891)) {
        foreach ($procId in (Get-Listeners $p)) {
            if ($procId -and $procId -gt 0) {
                Write-Host ("Stopping listener on {0} pid={1}" -f $p, $procId)
                Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            }
        }
    }
    $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue
    foreach ($wp in $procs) {
        $cmd = $wp.CommandLine
        if (-not $cmd) { continue }
        $hit = $false
        if ($cmd -like '*uvicorn*main:app*') { $hit = $true }
        if ($cmd -like '*uvicorn*aoi_ingest_app:app*') { $hit = $true }
        if ($cmd -like '*uvicorn*shop_ingest_app:app*') { $hit = $true }
        if ($cmd -like '*uvicorn*ems_gateway:app*') { $hit = $true }
        if ($cmd -like '*multiprocessing.spawn*') { $hit = $true }
        if ($cmd -like '*run_sync_worker*') { $hit = $true }
        if ($hit) {
            Write-Host "Stopping EMS process pid=$($wp.ProcessId)"
            Stop-Process -Id $wp.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
}

if ($Force) {
    Stop-EmsBackendProcesses
    Start-Sleep -Seconds 2
    # 再扫一次端口，确保幽灵监听清干净
    Stop-EmsBackendProcesses
    Start-Sleep -Seconds 1
}
elseif ((Get-Listeners $Port).Count -gt 0) {
    Write-Host "Port $Port already listening — restart API only (gateway/AOI untouched)"
    Write-Host "  Local: http://127.0.0.1:$Port"
    Write-Host "  LAN:   $PublicUrl"
    $restartScript = Join-Path $RepoRoot "scripts\restart_api_only.ps1"
    if (-not (Test-Path -LiteralPath $restartScript)) {
        Write-Host "ERROR: missing $restartScript"
        exit 1
    }
    & $restartScript
    exit $LASTEXITCODE
}

try {
    $ruleName = "EMS HTTP $Port"
    if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any | Out-Null
        Write-Host "Firewall rule added: $ruleName"
    }
} catch {
    Write-Host "Warning: firewall rule failed: $($_.Exception.Message)"
}

# Preflight warnings (do not block start)
$dbPath = Join-Path $Backend "ems.db"
if (-not (Test-Path $dbPath) -or ((Get-Item $dbPath).Length -lt 1MB)) {
    Write-Host "WARNING: ems.db missing or tiny — history will be empty until you import production DB."
}
$shareRoot = $env:EMS_SHARE_ROOT
if ($shareRoot -and -not (Test-Path -LiteralPath $shareRoot)) {
    Write-Host "WARNING: share root not reachable: $shareRoot"
    Write-Host "         Map the network drive / fix env\local.env, otherwise warehouse/HR sync cannot run."
}

$tempRoot = $env:TEMP
if ([string]::IsNullOrWhiteSpace($tempRoot)) { $tempRoot = [IO.Path]::GetTempPath() }
$ApiLog = Join-Path $tempRoot "ems-api-uvicorn.log"
$AoiLog = Join-Path $tempRoot "ems-aoi-ingest.log"
$ShopLog = Join-Path $tempRoot "ems-shop-ingest.log"
$GwLog = Join-Path $tempRoot "ems-gateway.log"
foreach ($f in @($Log, "$Log.err", $ApiLog, "$ApiLog.err", $AoiLog, "$AoiLog.err", $ShopLog, "$ShopLog.err", $GwLog, "$GwLog.err")) {
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}

# Multi-worker budget: workers×(size+overflow) must stay under Postgres max_connections.
if (-not $env:EMS_DB_POOL_SIZE) { $env:EMS_DB_POOL_SIZE = "8" }
if (-not $env:EMS_DB_MAX_OVERFLOW) { $env:EMS_DB_MAX_OVERFLOW = "7" }
Write-Host ("DB pool per process: size={0} overflow={1}" -f $env:EMS_DB_POOL_SIZE, $env:EMS_DB_MAX_OVERFLOW)

# 起多进程前单次 migrate，API lifespan 跳过 DDL
$MigrateScript = Join-Path $RepoRoot "scripts\run_db_migrate.ps1"
if (Test-Path -LiteralPath $MigrateScript) {
    & $MigrateScript
} else {
    $VenvPy = Join-Path $Backend ".venv\Scripts\python.exe"
    $env:PYTHONPATH = $Backend
    & $VenvPy -u (Join-Path $Backend "migrate.py")
    if ($LASTEXITCODE -ne 0) { throw "migrate.py failed" }
}
$env:EMS_SKIP_STARTUP_MIGRATE = "1"

$shopWorkers = if ($env:EMS_SHOP_UVICORN_WORKERS) { $env:EMS_SHOP_UVICORN_WORKERS } else { "2" }

# --- 1) AOI 采集独立进程（机台 /swiftmom 流量）---
$aoiProc = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("aoi_ingest_app:app","--host","127.0.0.1","--port","$AoiPort","--workers","2") `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $AoiLog `
    -RedirectStandardError "$AoiLog.err" `
    -WindowStyle Hidden `
    -PassThru
Write-Host ("AOI ingest started pid={0} :{1}" -f $aoiProc.Id, $AoiPort)

# --- 1b) 产线热路径（DIP 扫码 / ATE 推送）---
$shopProc = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("shop_ingest_app:app","--host","127.0.0.1","--port","$ShopPort","--workers",$shopWorkers) `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $ShopLog `
    -RedirectStandardError "$ShopLog.err" `
    -WindowStyle Hidden `
    -PassThru
Write-Host ("Shop ingest started pid={0} :{1} workers={2}" -f $shopProc.Id, $ShopPort, $shopWorkers)

# --- 2) 业务 API（不挂 /swiftmom / 产线热路径，多 worker）---
$env:EMS_SKIP_AOI_COLLECTOR = "1"
$env:EMS_SKIP_SHOP_INGEST = "1"
$apiWorkers = if ($env:EMS_UVICORN_WORKERS) { $env:EMS_UVICORN_WORKERS } else { "3" }
$apiProc = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("main:app","--host","127.0.0.1","--port","$ApiPort","--workers",$apiWorkers) `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $ApiLog `
    -RedirectStandardError "$ApiLog.err" `
    -WindowStyle Hidden `
    -PassThru
Remove-Item Env:EMS_SKIP_AOI_COLLECTOR -ErrorAction SilentlyContinue
Remove-Item Env:EMS_SKIP_SHOP_INGEST -ErrorAction SilentlyContinue
Write-Host ("API started pid={0} :{1} workers={2}" -f $apiProc.Id, $ApiPort, $apiWorkers)
Write-Host "Auto-sync in API: OFF (EMS_SYNC_IN_API=0)"

# --- 3) 网关 8888：/aoi → AOI，process-scan/ate → shop，其它 → API ---
$env:EMS_API_UPSTREAM = "http://127.0.0.1:$ApiPort"
$env:EMS_AOI_UPSTREAM = "http://127.0.0.1:$AoiPort"
$env:EMS_SHOP_UPSTREAM = "http://127.0.0.1:$ShopPort"
$gwProc = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("ems_gateway:app","--host",$BindHost,"--port","$Port") `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $GwLog `
    -RedirectStandardError "$GwLog.err" `
    -WindowStyle Hidden `
    -PassThru
Remove-Item Env:EMS_API_UPSTREAM -ErrorAction SilentlyContinue
Remove-Item Env:EMS_AOI_UPSTREAM -ErrorAction SilentlyContinue
Remove-Item Env:EMS_SHOP_UPSTREAM -ErrorAction SilentlyContinue
Write-Host ("Gateway started pid={0} :{1}" -f $gwProc.Id, $Port)
$Log = $GwLog
Write-EmsUpstreamsFile

# 独立同步 worker（与 API 分进程）
$SyncLog = Join-Path $tempRoot "ems-sync-worker.log"
$SyncErr = "$SyncLog.err"
$SyncPython = Join-Path $Backend ".venv\Scripts\python.exe"
$SyncScript = Join-Path $Backend "scripts\run_sync_worker.py"
if (-not (Test-Path -LiteralPath $SyncPython) -or -not (Test-Path -LiteralPath $SyncScript)) {
    Write-Host "WARNING: sync worker skipped (missing python or script)"
} else {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and ($_.CommandLine -match 'run_sync_worker') } |
        ForEach-Object {
            Write-Host "Stopping old sync worker pid=$($_.ProcessId)"
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    if ($SyncLog -and (Test-Path -LiteralPath $SyncLog)) {
        Remove-Item -LiteralPath $SyncLog -Force -ErrorAction SilentlyContinue
    }
    if ($SyncErr -and (Test-Path -LiteralPath $SyncErr)) {
        Remove-Item -LiteralPath $SyncErr -Force -ErrorAction SilentlyContinue
    }
    $env:EMS_SYNC_WORKER = "1"
    $syncProc = Start-Process -FilePath $SyncPython `
        -ArgumentList @("-u", $SyncScript) `
        -WorkingDirectory $Backend `
        -RedirectStandardOutput $SyncLog `
        -RedirectStandardError $SyncErr `
        -WindowStyle Hidden `
        -PassThru
    Remove-Item Env:EMS_SYNC_WORKER -ErrorAction SilentlyContinue
    Write-Host "Sync worker started pid=$($syncProc.Id) log=$SyncLog"
}

$ok = $false
for ($i = 1; $i -le 90; $i++) {
    if ($gwProc.HasExited -or $apiProc.HasExited -or $aoiProc.HasExited -or $shopProc.HasExited) {
        Write-Host "Process exited early gw=$($gwProc.ExitCode) api=$($apiProc.ExitCode) aoi=$($aoiProc.ExitCode) shop=$($shopProc.ExitCode)"
        foreach ($lf in @($GwLog, "$GwLog.err", $ApiLog, "$ApiLog.err", $AoiLog, "$AoiLog.err", $ShopLog, "$ShopLog.err")) {
            if (Test-Path -LiteralPath $lf) { Write-Host "---- $lf"; Get-Content -LiteralPath $lf -Tail 30 }
        }
        exit 1
    }
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) {
            $ok = $true
            break
        }
    }
    catch { }
    Start-Sleep -Seconds 1
    Write-Host "Waiting... $i/90"
}

if (-not $ok) {
    Write-Host "Start timeout. Recent log:"
    foreach ($lf in @($GwLog, "$GwLog.err", $ApiLog, "$ApiLog.err", $AoiLog, "$AoiLog.err", $ShopLog, "$ShopLog.err")) {
        if (Test-Path -LiteralPath $lf) { Write-Host "---- $lf"; Get-Content -LiteralPath $lf -Tail 40 }
    }
    exit 1
}

Write-Host ""
Write-Host "EMS ready (gateway + isolated AOI + shop ingest):"
Write-Host "  Local: http://127.0.0.1:$Port"
Write-Host "  LAN:   $PublicUrl"
Write-Host ("  Split: /aoi -> :{0}  |  process-scan/ate -> :{1}  |  API -> :{2} (workers={3})" -f $AoiPort, $ShopPort, $ApiPort, $apiWorkers)
Write-Host "  Tip:   if browser keeps spinning, do NOT open 192.168.2.168 (old plant)"
Write-Host "  Check: .\scripts\check_prod_ready.ps1"
