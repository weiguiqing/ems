# Clear today's entries from agent state so today's reports will be re-pushed.
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Cfg = Get-Content -Path (Join-Path $Here "config.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$StatePath = if ($Cfg.state_file) { [string]$Cfg.state_file } else { "D:\ate_agent_state.json" }
$day = (Get-Date).ToString("yyyy-MM-dd")
$dayCompact = (Get-Date).ToString("yyyyMMdd")

if (-not (Test-Path -LiteralPath $StatePath)) {
  Write-Host "state missing: $StatePath (nothing to clear)"
  exit 0
}

$bak = "$StatePath.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
Copy-Item -LiteralPath $StatePath -Destination $bak -Force
Write-Host "backup: $bak"

$obj = Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 | ConvertFrom-Json
$map = @{}
$removed = 0
$kept = 0
if ($null -ne $obj) {
  foreach ($p in $obj.PSObject.Properties) {
    $name = [string]$p.Name
    if ($name -like "*$day*" -or $name -like "*$dayCompact*" -or $name -like "*$($day.Replace('-','_'))*") {
      $removed++
      continue
    }
    $map[$name] = $p.Value
    $kept++
  }
}
($map | ConvertTo-Json -Depth 8) | Set-Content -LiteralPath $StatePath -Encoding UTF8
Write-Host ("done removed_today={0} kept={1}" -f $removed, $kept)
Write-Host "请重新运行 run_agent.bat；日志应出现 new_upload>0"
