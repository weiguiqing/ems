# Win7 / PS2 compatible ping — reads config.json
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
Add-Type -AssemblyName System.Web.Extensions
$Json = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$Json.MaxJsonLength = [int]::MaxValue
$raw = [System.IO.File]::ReadAllText((Join-Path $Here "config.json"), [System.Text.Encoding]::UTF8)
$cfg = $Json.DeserializeObject($raw)
$base = ([string]$cfg["ems_base"]).TrimEnd("/")
$url = $base + "/api/ate-machine/ping"
Write-Host ("EMS: " + $url)
Write-Host ("machine_id: " + [string]$cfg["machine_id"])
Write-Host ("watch_dir: " + [string]$cfg["watch_dir"])
try {
  $req = [System.Net.HttpWebRequest]::Create($url)
  $req.Method = "GET"
  $req.Timeout = 15000
  $req.Headers.Add("X-ATE-Gate-Key", [string]$cfg["gate_key"])
  $resp = $req.GetResponse()
  $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
  $text = $reader.ReadToEnd()
  $reader.Close()
  $resp.Close()
  Write-Host "RESULT: OK"
  Write-Host $text
  exit 0
} catch {
  Write-Host "RESULT: FAIL"
  Write-Host $_.Exception.Message
  exit 1
}
