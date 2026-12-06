$ErrorActionPreference = 'Continue'
$ApiBase = 'http://192.168.110.236:8888'
$AgentKey = if ($env:EMS_LABEL_AGENT_KEY) { $env:EMS_LABEL_AGENT_KEY.Trim() } else { '' }
function Add-AgentKey([string]$url) {
  if (-not $AgentKey) { return $url }
  $join = if ($url -match '\?') { '&' } else { '?' }
  return ($url + $join + 'agent_key=' + [uri]::EscapeDataString($AgentKey))
}
$PrinterName = 'TSC TE344'
$here = Split-Path -Parent $PSCommandPath
$log = Join-Path $here 'ems_print_log.txt'

function L([string]$m) {
  $line = '[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m
  Write-Host $line
  Add-Content -Path $log -Value $line -Encoding UTF8
}

L "API=$ApiBase"
L "Printer=$PrinterName"
try {
  $names = @(Get-Printer | Select-Object -ExpandProperty Name)
  L ("Installed: " + ($names -join ', '))
} catch {
  L ("Get-Printer fail: " + $_.Exception.Message)
}

try {
  $q = Invoke-RestMethod -Uri (Add-AgentKey "$ApiBase/api/packing/label-agent/queue?limit=10") -TimeoutSec 10
} catch {
  L ("QUEUE FAIL: " + $_.Exception.Message)
  L 'Cannot reach server. Check network / EMS-GW-8888 window on server.'
  exit 1
}

$jobs = @($q.jobs)
L ("pending=" + $jobs.Count)
if ($jobs.Count -eq 0) {
  L 'No pending jobs.'
  exit 0
}

Add-Type -AssemblyName System.Drawing
foreach ($job in $jobs) {
  $box = [string]$job.box_no
  $id = [string]$job.id
  L "---- $box ----"
  $tmp = Join-Path $env:TEMP ("ems_" + ($box -replace '[^A-Za-z0-9_-]','_') + '.png')
  try {
    $url = Add-AgentKey "$ApiBase/api/packing/label-agent/png/$([uri]::EscapeDataString($box))"
    Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing -TimeoutSec 30
    L ("downloaded bytes=" + (Get-Item $tmp).Length)

    $img = [System.Drawing.Image]::FromFile($tmp)
    $doc = New-Object System.Drawing.Printing.PrintDocument
    $doc.PrinterSettings.PrinterName = $PrinterName
    if (-not $doc.PrinterSettings.IsValid) { throw "Printer invalid: $PrinterName" }
    $sz = [int][math]::Round(80.0 / 25.4 * 100.0)
    try { $doc.DefaultPageSettings.PaperSize = New-Object System.Drawing.Printing.PaperSize('EMS80', $sz, $sz) } catch {}
    $doc.DefaultPageSettings.Margins = New-Object System.Drawing.Printing.Margins(0,0,0,0)
    $doc.OriginAtMargins = $false
    $script:__img = $img
    $doc.add_PrintPage({
      param($s,$e)
      $g = $e.Graphics
      $g.PageUnit = [System.Drawing.GraphicsUnit]::Display
      $g.TranslateTransform([single](-$e.PageSettings.HardMarginX), [single](-$e.PageSettings.HardMarginY))
      $pw = [double]$e.PageSettings.PaperSize.Width
      $ph = [double]$e.PageSettings.PaperSize.Height
      $g.DrawImage($script:__img, [single]0, [single]0, [single]($pw * 0.98), [single]($ph * 0.98))
      $e.HasMorePages = $false
    })
    $doc.Print()
    $doc.Dispose()
    $img.Dispose()
    Remove-Variable __img -Scope Script -ErrorAction SilentlyContinue
    L "PRINTED OK $box"

    $ack = @{ id = $id; ok = $true; detail = 'print_now' } | ConvertTo-Json -Compress
    Invoke-WebRequest -Uri (Add-AgentKey "$ApiBase/api/packing/label-agent/ack") -Method POST -Body $ack -ContentType 'application/json; charset=utf-8' -UseBasicParsing -TimeoutSec 10 | Out-Null
  } catch {
    L ("FAIL $box : " + $_.Exception.Message)
  }
}
L 'DONE'
