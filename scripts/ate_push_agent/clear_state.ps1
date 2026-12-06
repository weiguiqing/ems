# Clear state_file from config.json (Win7 OK)
$ErrorActionPreference = "Continue"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
Add-Type -AssemblyName System.Web.Extensions
$Json = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$cfg = $Json.DeserializeObject([System.IO.File]::ReadAllText((Join-Path $Here "config.json"), [System.Text.Encoding]::UTF8))
$sf = [string]$cfg["state_file"]
if (-not $sf) { $sf = "D:\ate_agent_state.json" }
if (Test-Path -LiteralPath $sf) {
  Remove-Item -Force -LiteralPath $sf
  Write-Host ("deleted " + $sf)
} else {
  Write-Host ("not found " + $sf)
}
$tmp = $sf + ".tmp"
if (Test-Path -LiteralPath $tmp) { Remove-Item -Force -LiteralPath $tmp }
