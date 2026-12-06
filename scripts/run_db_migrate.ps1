# 单次库结构迁移：须在拉起 uvicorn 多 worker 之前执行
# 用法：.\scripts\run_db_migrate.ps1
# 或由 restart_api_only / start_local_windows 自动调用
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (Test-Path "C:\EMS\backend\main.py") { $RepoRoot = "C:\EMS" }
$Backend = Join-Path $RepoRoot "backend"
$VenvPy = Join-Path $Backend ".venv\Scripts\python.exe"
$MigratePy = Join-Path $Backend "migrate.py"

if (-not (Test-Path -LiteralPath $VenvPy)) { throw "Missing $VenvPy" }
if (-not (Test-Path -LiteralPath $MigratePy)) { throw "Missing $MigratePy" }

# 继承/加载 DB 环境（与 restart_api_only 一致）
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
        if ($k -and -not [Environment]::GetEnvironmentVariable($k, "Process")) {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
}

Write-Host "=== DB migrate (once) ==="
$prev = $env:PYTHONPATH
$env:PYTHONPATH = $Backend
try {
    & $VenvPy -u $MigratePy
    if ($LASTEXITCODE -ne 0) { throw "migrate.py failed exit=$LASTEXITCODE" }
} finally {
    if ($null -eq $prev) { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue }
    else { $env:PYTHONPATH = $prev }
}
Write-Host "=== DB migrate OK ==="
