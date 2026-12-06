# 仅重启产线热路径 shop_ingest (:8892)；不动网关 / AOI / 业务 API / sync
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (Test-Path "C:\EMS\backend\main.py") { $RepoRoot = "C:\EMS" }
$Backend = Join-Path $RepoRoot "backend"
$VenvUvicorn = Join-Path $Backend ".venv\Scripts\uvicorn.exe"
$ShopPort = 8892
$ApiPort = 8897
$AoiPort = 8891
$Port = 8888
$ShopLog = Join-Path $env:TEMP "ems-shop-ingest.log"
# 默认 4：多工位 pending/repairs 与扫码并发时，2 worker 易把连扫堵死
$shopWorkers = if ($env:EMS_SHOP_UVICORN_WORKERS) { $env:EMS_SHOP_UVICORN_WORKERS } else { "4" }

if (-not (Test-Path $VenvUvicorn)) { throw "Missing $VenvUvicorn" }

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

Write-Host "=== ShopOnly: restart :$ShopPort; keep gateway/AOI/API/sync ==="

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

# 先收集 shop 父进程，再连同 multiprocessing worker 一起杀掉
# （父进程被杀后 orphan worker 仍会占 :8892，导致新旧代码混答）
$shopParentIds = [System.Collections.Generic.HashSet[int]]::new()
foreach ($procId in (Get-Listeners $ShopPort)) {
    if ($procId -and $procId -gt 0) { [void]$shopParentIds.Add([int]$procId) }
}
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and ($_.CommandLine -like '*uvicorn*shop_ingest_app:app*') } |
    ForEach-Object { [void]$shopParentIds.Add([int]$_.ProcessId) }

$killIds = [System.Collections.Generic.HashSet[int]]::new($shopParentIds)
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object {
    $cmd = $_.CommandLine
    if (-not $cmd) { return }
    if ($cmd -like '*uvicorn*shop_ingest_app:app*') {
        [void]$killIds.Add([int]$_.ProcessId)
        return
    }
    # spawn_main(parent_pid=XXXX) — 旧 shop worker
    if ($cmd -like '*multiprocessing.spawn*spawn_main*' -or $cmd -like '*spawn_main(parent_pid=*') {
        foreach ($parentId in $shopParentIds) {
            if ($cmd -like "*parent_pid=$parentId*") {
                [void]$killIds.Add([int]$_.ProcessId)
                break
            }
        }
    }
}
# 端口仍被未知 PID 占用时也强杀（含 Get-Process 已找不到的残留监听）
foreach ($procId in (Get-Listeners $ShopPort)) {
    if ($procId -and $procId -gt 0) { [void]$killIds.Add([int]$procId) }
}

foreach ($procId in @($killIds)) {
    if (-not $procId -or $procId -le 0) { continue }
    Write-Host "Stopping shop tree pid=$procId"
    cmd /c "taskkill /F /T /PID $procId >NUL 2>&1" | Out-Null
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 2
# 再扫一轮：仍 LISTEN 则继续杀
foreach ($procId in (Get-Listeners $ShopPort)) {
    if ($procId -and $procId -gt 0) {
        Write-Host "Stopping leftover listener pid=$procId"
        cmd /c "taskkill /F /T /PID $procId >NUL 2>&1" | Out-Null
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
}
Start-Sleep -Seconds 1

foreach ($f in @($ShopLog, "$ShopLog.err")) {
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}

if (-not $env:EMS_DB_POOL_SIZE) { $env:EMS_DB_POOL_SIZE = "4" }
if (-not $env:EMS_DB_MAX_OVERFLOW) { $env:EMS_DB_MAX_OVERFLOW = "4" }

$shopProc = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("shop_ingest_app:app", "--host", "127.0.0.1", "--port", "$ShopPort", "--workers", $shopWorkers) `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $ShopLog `
    -RedirectStandardError "$ShopLog.err" `
    -WindowStyle Hidden `
    -PassThru
Write-Host ("Shop ingest started pid={0} :{1} workers={2}" -f $shopProc.Id, $ShopPort, $shopWorkers)

$ok = $false
for ($i = 1; $i -le 40; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$ShopPort/api/health" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) {
            $ok = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $ok) {
    Write-Host "Shop health timeout. Log:"
    if (Test-Path "$ShopLog.err") { Get-Content "$ShopLog.err" -Tail 40 }
    exit 1
}

Write-Host "Shop ingest refreshed on :$ShopPort (gateway/AOI/API/sync untouched)"
exit 0
