# ApiOnly: restart business API (:8897) only
# keep gateway (:8888) / AOI (:8891) / shop ingest (:8892) / sync worker
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (Test-Path "C:\EMS\backend\main.py") { $RepoRoot = "C:\EMS" }
$Backend = Join-Path $RepoRoot "backend"
$VenvUvicorn = Join-Path $Backend ".venv\Scripts\uvicorn.exe"
$SyncPython = Join-Path $Backend ".venv\Scripts\python.exe"
$SyncScript = Join-Path $Backend "scripts\run_sync_worker.py"
# 8896 曾被僵尸 LISTEN 占死（请求打到旧代码）；现场 API 走 8897
$ApiPort = 8897
# 8890 曾被僵尸进程占死；现场 AOI 走 8891（与 runtime/ems_upstreams.json 一致）
$AoiPort = 8891
$ShopPort = 8892
$Port = 8888
$ApiLog = Join-Path $env:TEMP "ems-api-uvicorn.log"
$SyncLog = Join-Path $env:TEMP "ems-sync-worker.log"
$ShopLog = Join-Path $env:TEMP "ems-shop-ingest.log"
$apiWorkers = if ($env:EMS_UVICORN_WORKERS) { $env:EMS_UVICORN_WORKERS } else { "3" }
$shopWorkers = if ($env:EMS_SHOP_UVICORN_WORKERS) { $env:EMS_SHOP_UVICORN_WORKERS } else { "2" }

if (-not (Test-Path $VenvUvicorn)) { throw "Missing $VenvUvicorn" }

# load postgres / local env if present
foreach ($envFile in @(
    (Join-Path $Backend ".env.postgres"),
    (Join-Path $RepoRoot "env\local.env")
)) {
    if (-not (Test-Path -LiteralPath $envFile)) { continue }
    Get-Content -LiteralPath $envFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { return }
        $i = $line.IndexOf("=")
        $k = $line.Substring(0, $i).Trim()
        $v = $line.Substring($i + 1).Trim().Trim('"').Trim("'")
        if ($k) { [Environment]::SetEnvironmentVariable($k, $v, "Process") }
    }
}

function Get-Listeners([int]$p) {
    @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
}

Write-Host "=== ApiOnly: restart :$ApiPort only; keep :$Port / AOI:$AoiPort / shop:$ShopPort / sync ==="

if ((Get-Listeners $Port).Count -eq 0) {
    Write-Host "ERROR: gateway :$Port is not listening. Run start EMS cold start first, or full restart."
    exit 1
}

# upstreams for gateway hot-reload
$rt = Join-Path $Backend "runtime"
New-Item -ItemType Directory -Force -Path $rt | Out-Null
$uf = Join-Path $rt "ems_upstreams.json"
$payload = (@{
    api = "http://127.0.0.1:$ApiPort"
    aoi = "http://127.0.0.1:$AoiPort"
    shop = "http://127.0.0.1:$ShopPort"
    updated_at = (Get-Date).ToString("s")
} | ConvertTo-Json -Compress)
[System.IO.File]::WriteAllText($uf, $payload, (New-Object System.Text.UTF8Encoding $false))
Write-Host "Wrote $uf"

# 只停业务 API；不杀 8891 AOI、8892 shop、sync worker
function Stop-ApiTree {
    $killed = @{}
    foreach ($listenPort in @($ApiPort, 8896)) {
        foreach ($procId in (Get-Listeners $listenPort)) {
            if ($procId -and $procId -gt 0 -and -not $killed.ContainsKey($procId)) {
                Write-Host ("Stopping listener on {0} pid={1}" -f $listenPort, $procId)
                Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
                $killed[$procId] = $true
            }
        }
    }
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object {
        $cmd = $_.CommandLine
        if (-not $cmd) { return }
        $pidToKill = $null
        # 明确不杀：aoi_ingest / shop_ingest / gateway / sync
        if ($cmd -like '*uvicorn*aoi_ingest_app:app*') { return }
        if ($cmd -like '*uvicorn*shop_ingest_app:app*') { return }
        if ($cmd -like '*uvicorn*ems_gateway:app*') { return }
        if ($cmd -like '*run_sync_worker*') { return }
        if ($cmd -like '*uvicorn*main:app*') {
            $pidToKill = $_.ProcessId
        } elseif (
            $cmd -like '*multiprocessing.spawn*spawn_main*' -and
            $cmd -like '*parent_pid=*' -and
            ($killed.Keys | Where-Object { $cmd -like ("*parent_pid={0}*" -f $_) })
        ) {
            $pidToKill = $_.ProcessId
        }
        if ($pidToKill -and -not $killed.ContainsKey($pidToKill)) {
            Write-Host ("Stopping API/orphan pid={0}" -f $pidToKill)
            Stop-Process -Id $pidToKill -Force -ErrorAction SilentlyContinue
            $killed[$pidToKill] = $true
        }
    }
}

Stop-ApiTree
Start-Sleep -Seconds 2
if ((Get-Listeners $ApiPort).Count -gt 0) {
    Write-Host "WARNING: :$ApiPort still listening after first stop; retrying..."
    Stop-ApiTree
    Start-Sleep -Seconds 2
}
if ((Get-Listeners $ApiPort).Count -gt 0) {
    Write-Host ("ERROR: cannot free :{0} listeners={1}" -f $ApiPort, ((Get-Listeners $ApiPort) -join ','))
    exit 1
}

# 停 API 后、起 worker 前：单次 migrate，避免多 worker 并发 DDL 锁死
$MigrateScript = Join-Path $RepoRoot "scripts\run_db_migrate.ps1"
if (Test-Path -LiteralPath $MigrateScript) {
    & $MigrateScript
} else {
    Write-Host "WARNING: missing run_db_migrate.ps1 — falling back to inline migrate"
    $env:PYTHONPATH = $Backend
    & $SyncPython -u (Join-Path $Backend "migrate.py")
    if ($LASTEXITCODE -ne 0) { throw "migrate.py failed" }
}

foreach ($f in @($ApiLog, "$ApiLog.err")) {
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}

$env:EMS_SKIP_AOI_COLLECTOR = "1"
$env:EMS_SKIP_SHOP_INGEST = "1"
$env:EMS_SYNC_IN_API = "0"
$env:EMS_SKIP_STARTUP_AUDIT = "1"
$env:EMS_SKIP_STARTUP_MIGRATE = "1"
if (-not $env:EMS_DB_POOL_SIZE) { $env:EMS_DB_POOL_SIZE = "8" }
if (-not $env:EMS_DB_MAX_OVERFLOW) { $env:EMS_DB_MAX_OVERFLOW = "7" }

$apiProc = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("main:app", "--host", "127.0.0.1", "--port", "$ApiPort", "--workers", $apiWorkers) `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $ApiLog `
    -RedirectStandardError "$ApiLog.err" `
    -WindowStyle Hidden `
    -PassThru
Write-Host ("API started pid={0} :{1} workers={2}" -f $apiProc.Id, $ApiPort, $apiWorkers)

# shop 挂了则拉起（ApiOnly 不主动杀；这里只保活）
if ((Get-Listeners $ShopPort).Count -eq 0) {
    Write-Host "shop :$ShopPort not listening — starting shop_ingest"
    foreach ($f in @($ShopLog, "$ShopLog.err")) {
        if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
    }
    $shopProc = Start-Process -FilePath $VenvUvicorn `
        -ArgumentList @("shop_ingest_app:app", "--host", "127.0.0.1", "--port", "$ShopPort", "--workers", $shopWorkers) `
        -WorkingDirectory $Backend `
        -RedirectStandardOutput $ShopLog `
        -RedirectStandardError "$ShopLog.err" `
        -WindowStyle Hidden `
        -PassThru
    Write-Host ("Shop ingest started pid={0} :{1}" -f $shopProc.Id, $ShopPort)
} else {
    Write-Host "Shop ingest :$ShopPort already up (untouched)"
}

# sync 挂了则拉起；已在跑则不动
$syncRunning = $false
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.CommandLine -and ($_.CommandLine -like '*run_sync_worker*')) { $script:syncRunning = $true }
}
if (-not $syncRunning -and (Test-Path -LiteralPath $SyncPython) -and (Test-Path -LiteralPath $SyncScript)) {
    Write-Host "sync worker not running — starting"
    $syncProc = Start-Process -FilePath $SyncPython `
        -ArgumentList @("-u", $SyncScript) `
        -WorkingDirectory $Backend `
        -RedirectStandardOutput $SyncLog `
        -RedirectStandardError "$SyncLog.err" `
        -WindowStyle Hidden `
        -PassThru
    Write-Host ("Sync worker started pid={0}" -f $syncProc.Id)
} else {
    Write-Host "Sync worker already up (untouched)"
}

$ok = $false
for ($i = 1; $i -le 60; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$ApiPort/api/health" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) {
            $ok = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $ok) {
    Write-Host "API health timeout. Log:"
    if (Test-Path "$ApiLog.err") { Get-Content "$ApiLog.err" -Tail 40 }
    exit 1
}

try {
    $viaGw = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 3
    if ($viaGw.StatusCode -ge 500) { throw "gateway status $($viaGw.StatusCode)" }
} catch {
    Write-Host "WARNING: gateway via :$Port failed. Run restart-gateway bat if needed."
}

Write-Host "EMS API refreshed on :$ApiPort (gateway/AOI/shop/sync untouched)"
exit 0
