# 前端 build → backend/static/vue，然后重启业务 API + 产线 shop（扫码走 8892）
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (Test-Path "C:\EMS\backend\main.py") { $RepoRoot = "C:\EMS" }
$Frontend = Join-Path $RepoRoot "frontend"
$OutDir = Join-Path $RepoRoot "backend\static\vue"
$RestartApi = Join-Path $RepoRoot "scripts\restart_api_only.ps1"
$RestartShop = Join-Path $RepoRoot "scripts\restart_shop_only.ps1"

Write-Host "=== Build frontend → $OutDir ==="
Push-Location $Frontend
try {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "未找到 npm，请先安装 Node.js 18+"
    }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "npm run build failed ($LASTEXITCODE)" }
} finally {
    Pop-Location
}
if (-not (Test-Path -LiteralPath (Join-Path $OutDir "index.html"))) {
    throw "Build missing index.html under $OutDir"
}
Write-Host "Build OK: $OutDir"

Write-Host "=== Restart API (:8897) ==="
& $RestartApi
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "=== Restart shop ingest (:8892，扫码/已扫走这里) ==="
& $RestartShop
exit $LASTEXITCODE
