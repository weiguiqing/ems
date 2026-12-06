# ATE -> EMS push agent (PowerShell, no Python required)
# A139: watch D:\测试文件\ATE测试记录
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$CfgPath = Join-Path $Here "config.json"

function Write-Log([string]$Msg, [string]$LogFile) {
  $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Msg
  Write-Host $line
  try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 } catch {}
}

function Load-JsonFile([string]$Path) {
  if (-not (Test-Path $Path)) { throw "missing config: $Path" }
  return (Get-Content -Path $Path -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Save-State([string]$Path, $State) {
  $json = $State | ConvertTo-Json -Depth 8
  $tmp = "$Path.tmp"
  Set-Content -Path $tmp -Value $json -Encoding UTF8
  Move-Item -Force $tmp $Path
}

function Load-State([string]$Path) {
  if (-not (Test-Path $Path)) { return @{} }
  try {
    $obj = Get-Content -Path $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    $map = @{}
    if ($null -eq $obj) { return $map }
    foreach ($p in $obj.PSObject.Properties) {
      $map[$p.Name] = $p.Value
    }
    return $map
  } catch {
    return @{}
  }
}

function Test-EmsPing($Cfg) {
  $url = ($Cfg.ems_base.TrimEnd("/")) + "/api/ate-machine/ping"
  $headers = @{ "X-ATE-Gate-Key" = [string]$Cfg.gate_key }
  try {
    $resp = Invoke-RestMethod -Uri $url -Headers $headers -Method GET -TimeoutSec 15
    return @{ ok = $true; detail = ($resp | ConvertTo-Json -Compress) }
  } catch {
    return @{ ok = $false; detail = $_.Exception.Message }
  }
}

function Push-OneFile($Cfg, [string]$Full, [string]$Rel, [double]$Mtime) {
  $url = ($Cfg.ems_base.TrimEnd("/")) + "/api/ate-machine/push"
  $boundary = "----EMSAteBoundary7MA4YWxkTrZu0gW"
  $fileBytes = [System.IO.File]::ReadAllBytes($Full)
  if ($fileBytes.Length -eq 0) { return @{ ok = $false; detail = "empty" } }

  $enc = [System.Text.Encoding]::UTF8
  $nl = "`r`n"
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append("--$boundary$nl")
  [void]$sb.Append("Content-Disposition: form-data; name=`"machine_id`"$nl$nl")
  [void]$sb.Append(([string]$Cfg.machine_id) + $nl)
  [void]$sb.Append("--$boundary$nl")
  [void]$sb.Append("Content-Disposition: form-data; name=`"rel_path`"$nl$nl")
  [void]$sb.Append($Rel + $nl)
  [void]$sb.Append("--$boundary$nl")
  [void]$sb.Append("Content-Disposition: form-data; name=`"file_mtime`"$nl$nl")
  [void]$sb.Append(("$Mtime") + $nl)

  $name = [System.IO.Path]::GetFileName($Full)
  [void]$sb.Append("--$boundary$nl")
  [void]$sb.Append("Content-Disposition: form-data; name=`"file`"; filename=`"$name`"$nl")
  [void]$sb.Append("Content-Type: application/octet-stream$nl$nl")

  $prefix = $enc.GetBytes($sb.ToString())
  $suffix = $enc.GetBytes("$nl--$boundary--$nl")
  $body = New-Object byte[] ($prefix.Length + $fileBytes.Length + $suffix.Length)
  [System.Buffer]::BlockCopy($prefix, 0, $body, 0, $prefix.Length)
  [System.Buffer]::BlockCopy($fileBytes, 0, $body, $prefix.Length, $fileBytes.Length)
  [System.Buffer]::BlockCopy($suffix, 0, $body, $prefix.Length + $fileBytes.Length, $suffix.Length)

  try {
    $req = [System.Net.HttpWebRequest]::Create($url)
    $req.Method = "POST"
    $req.Timeout = 120000
    $req.ReadWriteTimeout = 120000
    $req.ContentType = "multipart/form-data; boundary=$boundary"
    $req.Headers.Add("X-ATE-Gate-Key", [string]$Cfg.gate_key)
    $req.ContentLength = $body.Length
    $stream = $req.GetRequestStream()
    $stream.Write($body, 0, $body.Length)
    $stream.Close()
    $resp = $req.GetResponse()
    $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
    $text = $reader.ReadToEnd()
    $reader.Close()
    $resp.Close()
    return @{ ok = $true; detail = $text.Substring(0, [Math]::Min(300, $text.Length)) }
  } catch [System.Net.WebException] {
    $ex = $_.Exception
    $msg = $ex.Message
    try {
      if ($ex.Response) {
        $reader = New-Object System.IO.StreamReader($ex.Response.GetResponseStream())
        $msg = "{0} {1}" -f $ex.Message, $reader.ReadToEnd()
        $reader.Close()
      }
    } catch {}
    return @{ ok = $false; detail = $msg.Substring(0, [Math]::Min(300, $msg.Length)) }
  } catch {
    return @{ ok = $false; detail = $_.Exception.Message }
  }
}

function Scan-Once($Cfg, $State, [string]$LogFile) {
  $watch = [string]$Cfg.watch_dir
  if (-not (Test-Path -LiteralPath $watch)) {
    Write-Log "watch_dir missing: $watch" $LogFile
    return $State
  }
  $suffixes = @(".csv", ".txt", ".xlsx", ".xlsm", ".xls")
  if ($Cfg.suffixes) { $suffixes = @($Cfg.suffixes) }
  $pathContains = @()
  if ($Cfg.path_contains) { $pathContains = @($Cfg.path_contains) }
  $onlyToday = $false
  if ($null -ne $Cfg.only_today) { $onlyToday = [bool]$Cfg.only_today }
  $dayStart = (Get-Date).Date
  $maxNew = 0
  if ($null -ne $Cfg.max_upload_per_round) { $maxNew = [int]$Cfg.max_upload_per_round }

  $uploaded = 0; $already = 0; $failed = 0
  $files = @(Get-ChildItem -LiteralPath $watch -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object {
      if ($suffixes -notcontains $_.Extension.ToLower()) { return $false }
      if ($pathContains.Count -gt 0) {
        $hit = $false
        foreach ($p in $pathContains) {
          if ($_.FullName -like ("*{0}*" -f $p)) { $hit = $true; break }
        }
        if (-not $hit) { return $false }
      }
      if ($onlyToday -and $_.LastWriteTime -lt $dayStart) { return $false }
      $true
    } |
    Sort-Object LastWriteTime -Descending)
  Write-Log ("scan found={0} under {1} only_today={2}" -f $files.Count, $watch, $onlyToday) $LogFile

  foreach ($f in $files) {
    if ($maxNew -gt 0 -and $uploaded -ge $maxNew) { break }
    $full = $f.FullName
    $rel = $full.Substring($watch.TrimEnd("\").Length).TrimStart("\").Replace("\", "/")
    $mtimeF = [double](([DateTime]$f.LastWriteTimeUtc) - [DateTime]"1970-01-01Z").TotalSeconds
    $size = [int64]$f.Length
    $prev = $State[$rel]
    if ($prev -and $prev.ok -and ([Math]::Abs([double]$prev.mtime - $mtimeF) -lt 1) -and ([int64]$prev.size -eq $size)) {
      $already++
      continue
    }
    $r = Push-OneFile $Cfg $full $rel $mtimeF
    $State[$rel] = @{ mtime = $mtimeF; size = $size; ok = [bool]$r.ok; at = (Get-Date).ToString("s") }
    if ($r.ok) {
      $uploaded++
      Write-Log ("OK {0} {1}" -f $rel, $r.detail) $LogFile
    } else {
      $failed++
      Write-Log ("FAIL {0} {1}" -f $rel, $r.detail) $LogFile
    }
    Start-Sleep -Milliseconds 50
  }
  # already=已成功推过，不是失败；uploaded=本轮新推
  Write-Log ("round new_upload={0} failed={1} already_pushed={2} (already=已推过可忽略)" -f $uploaded, $failed, $already) $LogFile
  return $State
}

# ---- main ----
$Cfg = Load-JsonFile $CfgPath
$LogFile = if ($Cfg.log_file) { [string]$Cfg.log_file } else { "D:\ate_agent.log" }
$StatePath = if ($Cfg.state_file) { [string]$Cfg.state_file } else { "D:\ate_agent_state.json" }
$Interval = [Math]::Max(10, [int]($Cfg.interval_sec))
if (-not $Interval) { $Interval = 30 }

$ot = $false
if ($null -ne $Cfg.only_today) { $ot = [bool]$Cfg.only_today }
Write-Log ("agent start ems={0} machine={1} customer={2} watch={3} interval={4}s only_today={5}" -f `
  $Cfg.ems_base, $Cfg.machine_id, $Cfg.customer, $Cfg.watch_dir, $Interval, $ot) $LogFile
Write-Log "说明: already_pushed=以前已成功推过(不是失败); new_upload=本轮新推。要重推今天请跑 reset_today_state.bat" $LogFile

$ping = Test-EmsPing $Cfg
if ($ping.ok) {
  Write-Log ("ping ok {0}" -f $ping.detail) $LogFile
} else {
  Write-Log ("ping FAIL {0} (will keep retrying)" -f $ping.detail) $LogFile
}

$State = Load-State $StatePath
while ($true) {
  try {
    $State = Scan-Once $Cfg $State $LogFile
    Save-State $StatePath $State
  } catch {
    Write-Log ("ERROR {0}" -f $_.Exception.Message) $LogFile
  }
  Start-Sleep -Seconds $Interval
}
