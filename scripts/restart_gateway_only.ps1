# 仅重启网关 :8888，纠正上游指向；不动 AOI / shop / API / sync
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (Test-Path "C:\EMS\backend\main.py") { $RepoRoot = "C:\EMS" }
$Backend = Join-Path $RepoRoot "backend"
$VenvUvicorn = Join-Path $Backend ".venv\Scripts\uvicorn.exe"
$GwLog = Join-Path $env:TEMP "ems-gateway.log"
# 与 restart_api_only / ems_upstreams.json 对齐
$ApiPort = 8897
$AoiPort = 8891
$ShopPort = 8892
$Port = 8888

if (-not (Test-Path $VenvUvicorn)) { throw "Missing $VenvUvicorn" }

$rt = Join-Path $Backend "runtime"
New-Item -ItemType Directory -Force -Path $rt | Out-Null
$uf = Join-Path $rt "ems_upstreams.json"
$payload = (@{
    api = "http://127.0.0.1:$ApiPort"
    aoi = "http://127.0.0.1:$AoiPort"
    shop = "http://127.0.0.1:$ShopPort"
    updated_at = (Get-Date).ToString("s")
} | ConvertTo-Json -Compress)
# 无 BOM，避免网关读 upstreams 失败回落到 8896
[System.IO.File]::WriteAllText($uf, $payload, (New-Object System.Text.UTF8Encoding $false))
Write-Host "Wrote $uf"

foreach ($procId in @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique)) {
    if ($procId -and $procId -gt 0) {
        Write-Host "Stopping gateway listener pid=$procId"
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
}
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and ($_.CommandLine -like '*uvicorn*ems_gateway:app*') } |
    ForEach-Object {
        Write-Host "Stopping gateway pid=$($_.ProcessId)"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 1

foreach ($f in @($GwLog, "$GwLog.err")) {
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}

Remove-Item Env:EMS_API_UPSTREAM -ErrorAction SilentlyContinue
Remove-Item Env:EMS_AOI_UPSTREAM -ErrorAction SilentlyContinue
Remove-Item Env:EMS_SHOP_UPSTREAM -ErrorAction SilentlyContinue
$env:EMS_API_UPSTREAM = "http://127.0.0.1:$ApiPort"
$env:EMS_AOI_UPSTREAM = "http://127.0.0.1:$AoiPort"
$env:EMS_SHOP_UPSTREAM = "http://127.0.0.1:$ShopPort"
$gw = Start-Process -FilePath $VenvUvicorn `
    -ArgumentList @("ems_gateway:app", "--host", "0.0.0.0", "--port", "$Port") `
    -WorkingDirectory $Backend `
    -RedirectStandardOutput $GwLog `
    -RedirectStandardError "$GwLog.err" `
    -WindowStyle Hidden `
    -PassThru
Remove-Item Env:EMS_API_UPSTREAM -ErrorAction SilentlyContinue
Remove-Item Env:EMS_AOI_UPSTREAM -ErrorAction SilentlyContinue
Remove-Item Env:EMS_SHOP_UPSTREAM -ErrorAction SilentlyContinue
Write-Host "Gateway started pid=$($gw.Id)"

$ok = $false
for ($i = 1; $i -le 20; $i++) {
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/gateway-health" -TimeoutSec 2
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) {
            Write-Host ("OK api={0} aoi={1} shop={2}" -f $h.api, $h.aoi, $h.shop)
            $ok = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $ok) {
    Write-Host "FAIL. Log:"
    if (Test-Path "$GwLog.err") { Get-Content "$GwLog.err" -Tail 30 }
    exit 1
}
