# EMS packing PC silent label print agent
# Poll server queue -> download PNG -> print to TSC TE344 via .NET 80x80
# Keep this window open.

$ErrorActionPreference = 'Continue'
$ApiBase = if ($env:EMS_PUBLIC_URL) { $env:EMS_PUBLIC_URL.TrimEnd('/') } else { 'http://192.168.110.236:8888' }
$AgentKey = if ($env:EMS_LABEL_AGENT_KEY) { $env:EMS_LABEL_AGENT_KEY.Trim() } else { '' }
function Add-AgentKey([string]$url) {
  if (-not $AgentKey) { return $url }
  $join = if ($url -match '\?') { '&' } else { '?' }
  return ($url + $join + 'agent_key=' + [uri]::EscapeDataString($AgentKey))
}
$PrinterName = if ($env:EMS_LABEL_PRINTER) { $env:EMS_LABEL_PRINTER } else { 'TSC TE344' }
$PollSec = 1.5
$script:pollCount = 0

function Normalize-StationId([string]$raw) {
  # Only login username. "吴凯强 (61251)" -> "61251"
  $s = if ($null -eq $raw) { '' } else { $raw.Trim() }
  if (-not $s) { return '' }
  $m = [regex]::Match($s, '\(([^()]*)\)\s*$')
  if ($m.Success -and $m.Groups[1].Value.Trim()) {
    return $m.Groups[1].Value.Trim()
  }
  return $s
}

function Get-StationId {
  if ($env:EMS_LABEL_STATION_ID) {
    $s = Normalize-StationId $env:EMS_LABEL_STATION_ID
    if ($s) { return $s }
  }
  $p = Join-Path $PSScriptRoot 'local_station_id.txt'
  if (Test-Path $p) {
    try {
      $raw = (Get-Content -LiteralPath $p -TotalCount 1 -Encoding Default | Out-String).Trim()
      $s = Normalize-StationId $raw
      if ($s) { return $s }
    } catch { }
  }
  return ''
}

$StationId = Get-StationId

function Write-Log([string]$msg) {
  $ts = Get-Date -Format 'HH:mm:ss'
  Write-Host "[$ts] $msg"
}

function Add-Station([string]$url) {
  if (-not $StationId) { return $url }
  $join = if ($url -match '\?') { '&' } else { '?' }
  return ($url + $join + 'station_id=' + [uri]::EscapeDataString($StationId))
}

function Get-PrinterNames {
  try { @(Get-Printer | Select-Object -ExpandProperty Name) } catch { @() }
}

function Resolve-Printer([string]$preferred) {
  $names = Get-PrinterNames
  if ($preferred) {
    $hit = $names | Where-Object { $_.ToLower() -eq $preferred.ToLower() } | Select-Object -First 1
    if ($hit) { return $hit }
    return $preferred
  }
  $tsc = $names | Where-Object { $_ -match 'TSC|TE344|TE310' } | Select-Object -First 1
  if ($tsc) { return $tsc }
  $names | Where-Object { $_ -notmatch 'PDF|XPS|OneNote|Fax|WPS' } | Select-Object -First 1
}

function Print-Png80([string]$file, [string]$printer) {
  Add-Type -AssemblyName System.Drawing -ErrorAction Stop
  $img = [System.Drawing.Image]::FromFile($file)
  $doc = New-Object System.Drawing.Printing.PrintDocument
  $doc.PrinterSettings.PrinterName = $printer
  if (-not $doc.PrinterSettings.IsValid) {
    $img.Dispose()
    throw "Invalid printer: $printer"
  }

  $sz = [int][math]::Round(80.0 / 25.4 * 100.0) # ~315
  try {
    $paper = New-Object System.Drawing.Printing.PaperSize('EMS80', $sz, $sz)
    $doc.DefaultPageSettings.PaperSize = $paper
  } catch { }
  try {
    foreach ($ps in $doc.PrinterSettings.PaperSizes) {
      if ($ps.PaperName -match '80') {
        $doc.DefaultPageSettings.PaperSize = $ps
        Write-Log "Paper: $($ps.PaperName)"
        break
      }
    }
  } catch { }

  $scale = 0.98
  $oxMm = 0.0
  $oyMm = 0.0
  if ($env:EMS_LABEL_SCALE) { [void][double]::TryParse($env:EMS_LABEL_SCALE, [ref]$scale) }
  if ($env:EMS_LABEL_OFFSET_X_MM) { [void][double]::TryParse($env:EMS_LABEL_OFFSET_X_MM, [ref]$oxMm) }
  if ($env:EMS_LABEL_OFFSET_Y_MM) { [void][double]::TryParse($env:EMS_LABEL_OFFSET_Y_MM, [ref]$oyMm) }

  $doc.DefaultPageSettings.Landscape = $false
  $doc.DefaultPageSettings.Margins = New-Object System.Drawing.Printing.Margins(0, 0, 0, 0)
  $doc.OriginAtMargins = $false

  $script:__img = $img
  $script:__scale = $scale
  $script:__oxMm = $oxMm
  $script:__oyMm = $oyMm
  $doc.add_PrintPage({
    param($s, $e)
    $g = $e.Graphics
    $g.PageUnit = [System.Drawing.GraphicsUnit]::Display
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
    $hx = [double]$e.PageSettings.HardMarginX
    $hy = [double]$e.PageSettings.HardMarginY
    $g.TranslateTransform([single](-$hx), [single](-$hy))
    $pw = [double]$e.PageSettings.PaperSize.Width
    $ph = [double]$e.PageSettings.PaperSize.Height
    $ox = ($script:__oxMm / 25.4) * 100.0
    $oy = ($script:__oyMm / 25.4) * 100.0
    $dw = $pw * $script:__scale
    $dh = $ph * $script:__scale
    $ox += ($pw - $dw) / 2.0
    $oy += ($ph - $dh) / 2.0
    $g.DrawImage($script:__img, [single]$ox, [single]$oy, [single]$dw, [single]$dh)
    $e.HasMorePages = $false
  })

  try {
    $doc.Print()
    Write-Log "Printed PNG -> $printer (80x80 scale=$scale)"
  } finally {
    $doc.Dispose()
    $img.Dispose()
    Remove-Variable __img, __scale, __oxMm, __oyMm -Scope Script -ErrorAction SilentlyContinue
  }
}

function Get-LocalLabelName {
  $p = Join-Path $PSScriptRoot 'local_label_name.txt'
  if (-not (Test-Path $p)) { return '' }
  try {
    $raw = (Get-Content -LiteralPath $p -TotalCount 1 -Encoding Default | Out-String).Trim()
    return $raw
  } catch { return '' }
}

function Invoke-JobPrint($job) {
  $boxNo = [string]$job.box_no
  $id = [string]$job.id
  $printer = Resolve-Printer $PrinterName
  if (-not $printer) { throw 'No TSC printer' }

  $pngUrl = "$ApiBase/api/packing/label-agent/png/$([uri]::EscapeDataString($boxNo))"
  $labelName = Get-LocalLabelName
  if ($labelName) {
    # 无 agent_key 时必须用 ?supplier=，不能写死 &（否则整段被当成箱号 → 404）
    $join = if ($pngUrl -match '\?') { '&' } else { '?' }
    $pngUrl = $pngUrl + $join + 'supplier=' + [uri]::EscapeDataString($labelName)
  }
  $pngUrl = Add-AgentKey $pngUrl
  $tmp = Join-Path $env:TEMP ("ems_box_label_" + ($boxNo -replace '[^A-Za-z0-9_-]', '_') + '.png')
  Write-Log "Download PNG $boxNo$(if ($labelName) { " supplier=$labelName" } else { '' })"
  Invoke-WebRequest -Uri $pngUrl -OutFile $tmp -UseBasicParsing -TimeoutSec 20
  if (-not (Test-Path $tmp) -or ((Get-Item $tmp).Length -lt 500)) { throw 'PNG empty' }
  Write-Log "Print $boxNo size=$((Get-Item $tmp).Length)"
  Print-Png80 $tmp $printer

  if ($id) {
    $ackBody = @{ id = $id; ok = $true; detail = "printed:$printer" } | ConvertTo-Json -Compress
    Invoke-WebRequest -Uri (Add-AgentKey "$ApiBase/api/packing/label-agent/ack") -Method POST -Body $ackBody -ContentType 'application/json; charset=utf-8' -UseBasicParsing -TimeoutSec 10 | Out-Null
  }
  Write-Log "OK $boxNo"
}

$picked = Resolve-Printer $PrinterName
# 启动时刻：只打这之后新入队的；旧积压一律跳过/清空，避免一开就狂打历史标签
# 兼容旧 PowerShell / .NET（第三台等机子可能没有 -notin / ToUnixTimeSeconds）
try {
  $script:startedUnix = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
} catch {
  $epoch = New-Object DateTime 1970, 1, 1, 0, 0, 0, ([DateTimeKind]::Utc)
  $script:startedUnix = [int64]([DateTime]::UtcNow - $epoch).TotalSeconds
}
$ClearOnStart = $true
if ($env:EMS_LABEL_CLEAR_ON_START) {
  $clearFlag = $env:EMS_LABEL_CLEAR_ON_START.Trim().ToLower()
  # 不用 -notin（PS2 会解析成「-」减法报错）
  $ClearOnStart = -not (@('0', 'false', 'no', 'n', 'off') -contains $clearFlag)
}

Write-Log "EMS label agent (PNG -> TSC, no Chrome)"
Write-Log "API: $ApiBase"
Write-Log "Using: $picked"
if ($StationId) {
  Write-Log "Station: $StationId (only this PC jobs)"
} else {
  Write-Log "WARN: no station id — set local_station_id.txt (包装1/包装2). Without it only legacy unscoped jobs print."
}
Write-Log "Keep this window OPEN"

try {
  $q = Invoke-RestMethod -Uri (Add-Station (Add-AgentKey "$ApiBase/api/packing/label-agent/queue?limit=5")) -TimeoutSec 8
  Write-Log ("Server OK pending=" + @($q.jobs).Count)
} catch {
  Write-Log "WARN connect: $($_.Exception.Message)"
}

if ($ClearOnStart) {
  try {
    $clrBody = @{ detail = 'agent_start_clear'; station_id = $StationId } | ConvertTo-Json -Compress
    $clr = Invoke-RestMethod -Uri (Add-AgentKey "$ApiBase/api/packing/label-agent/clear-queue") -Method POST -Body $clrBody -ContentType 'application/json; charset=utf-8' -TimeoutSec 10
    Write-Log ("Cleared old queue jobs=" + [int]$clr.cleared + " (fresh start, station=$StationId)")
  } catch {
    Write-Log "WARN clear-queue: $($_.Exception.Message) — will skip jobs older than start"
  }
}

Write-Log "Waiting for NEW seals only..."

while ($true) {
  try {
    $script:pollCount++
    $q = Invoke-RestMethod -Uri (Add-Station (Add-AgentKey "$ApiBase/api/packing/label-agent/queue?limit=10")) -TimeoutSec 8
    $jobs = @($q.jobs)
    if (($script:pollCount % 10) -eq 0) {
      Write-Log ("heartbeat pending=" + $jobs.Count)
    }
    foreach ($job in $jobs) {
      if (-not $job) { continue }
      $created = 0.0
      try { $created = [double]$job.created_at } catch { $created = 0.0 }
      if ($created -gt 0 -and $created -lt $script:startedUnix) {
        Write-Log "Skip old job $($job.id) box=$($job.box_no)"
        try {
          $ackBody = @{ id = [string]$job.id; ok = $false; detail = 'skipped_old_on_agent_start' } | ConvertTo-Json -Compress
          Invoke-WebRequest -Uri (Add-AgentKey "$ApiBase/api/packing/label-agent/ack") -Method POST -Body $ackBody -ContentType 'application/json; charset=utf-8' -UseBasicParsing -TimeoutSec 8 | Out-Null
        } catch { }
        continue
      }
      try {
        Write-Log "Job $($job.id) box=$($job.box_no)"
        Invoke-JobPrint $job
      } catch {
        Write-Log "FAIL $($job.box_no): $($_.Exception.Message)"
        try {
          $ackBody = @{ id = [string]$job.id; ok = $false; detail = $_.Exception.Message } | ConvertTo-Json -Compress
          Invoke-WebRequest -Uri (Add-AgentKey "$ApiBase/api/packing/label-agent/ack") -Method POST -Body $ackBody -ContentType 'application/json; charset=utf-8' -UseBasicParsing -TimeoutSec 8 | Out-Null
        } catch { }
      }
    }
  } catch {
    Write-Log "Poll error: $($_.Exception.Message)"
  }
  Start-Sleep -Seconds $PollSec
}
