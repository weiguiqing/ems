# ATE -> EMS push agent (PowerShell)
# Win7 / PowerShell 2.0 compatible
# A061: watch E:\ATE测试报告
$ErrorActionPreference = "Continue"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$CfgPath = Join-Path $Here "config.json"

Add-Type -AssemblyName System.Web.Extensions
$script:Json = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$script:Json.MaxJsonLength = [int]::MaxValue

function Read-TextFile([string]$Path) {
  # 写字板/记事本可能存成 UTF-16 或系统 ANSI；先按 BOM/内容自动识别，避免中文路径乱码
  $bytes = [System.IO.File]::ReadAllBytes($Path)
  if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) {
    return [System.Text.Encoding]::Unicode.GetString($bytes, 2, $bytes.Length - 2)
  }
  if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFE -and $bytes[1] -eq 0xFF) {
    return [System.Text.Encoding]::BigEndianUnicode.GetString($bytes, 2, $bytes.Length - 2)
  }
  if ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
    return [System.Text.Encoding]::UTF8.GetString($bytes, 3, $bytes.Length - 3)
  }
  $utf8 = New-Object System.Text.UTF8Encoding $false, $true
  try {
    return $utf8.GetString($bytes)
  } catch {
    try {
      return [System.Text.Encoding]::GetEncoding(936).GetString($bytes)
    } catch {
      return [System.Text.Encoding]::Default.GetString($bytes)
    }
  }
}

function Write-TextFile([string]$Path, [string]$Text) {
  $utf8 = New-Object System.Text.UTF8Encoding $false
  [System.IO.File]::WriteAllText($Path, $Text, $utf8)
}

function ConvertTo-Hash($obj) {
  $h = @{}
  if ($null -eq $obj) { return $h }
  if ($obj -is [System.Collections.IDictionary]) {
    foreach ($k in @($obj.Keys)) {
      $v = $obj[$k]
      if ($v -is [System.Collections.IDictionary]) {
        $h[[string]$k] = ConvertTo-Hash $v
      } else {
        $h[[string]$k] = $v
      }
    }
    return $h
  }
  foreach ($p in $obj.PSObject.Properties) {
    if ($p.MemberType -ne "NoteProperty" -and $p.MemberType -ne "Property") { continue }
    $v = $p.Value
    if ($v -is [System.Collections.IDictionary]) {
      $h[$p.Name] = ConvertTo-Hash $v
    } else {
      $h[$p.Name] = $v
    }
  }
  return $h
}

function Escape-JsonStr([string]$s) {
  if ($null -eq $s) { return "" }
  $t = [string]$s
  $t = $t.Replace("\", "\\")
  $t = $t.Replace('"', '\"')
  $t = $t.Replace("`r", "\r")
  $t = $t.Replace("`n", "\n")
  $t = $t.Replace("`t", "\t")
  return $t
}

function Write-Log([string]$Msg, [string]$LogFile) {
  $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Msg
  Write-Host $line
  try {
    [System.IO.File]::AppendAllText($LogFile, $line + [Environment]::NewLine, [System.Text.Encoding]::UTF8)
  } catch {}
}

function Load-JsonFile([string]$Path) {
  if (-not (Test-Path $Path)) { throw "missing config: $Path" }
  $raw = Read-TextFile $Path
  $obj = $script:Json.DeserializeObject($raw)
  return (ConvertTo-Hash $obj)
}

# Manual JSON — never call JavaScriptSerializer.Serialize on PS objects (Win7 circular ref)
function Save-State([string]$Path, $State) {
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append("{")
  $first = $true
  if ($null -ne $State) {
    foreach ($k in @($State.Keys)) {
      $rel = [string]$k
      $e = $State[$k]
      $mtime = 0.0
      $size = [int64]0
      $ok = $false
      $at = ""
      if ($null -ne $e) {
        try { $mtime = [double]$e["mtime"] } catch { try { $mtime = [double]$e.mtime } catch {} }
        try { $size = [int64]$e["size"] } catch { try { $size = [int64]$e.size } catch {} }
        try { $ok = [bool]$e["ok"] } catch { try { $ok = [bool]$e.ok } catch {} }
        try { $at = [string]$e["at"] } catch { try { $at = [string]$e.at } catch {} }
      }
      if (-not $first) { [void]$sb.Append(",") }
      $first = $false
      $okStr = "false"
      if ($ok) { $okStr = "true" }
      $mtimeStr = $mtime.ToString([System.Globalization.CultureInfo]::InvariantCulture)
      [void]$sb.Append(('"{0}":{{"mtime":{1},"size":{2},"ok":{3},"at":"{4}"}}' -f `
        (Escape-JsonStr $rel), $mtimeStr, $size, $okStr, (Escape-JsonStr $at)))
    }
  }
  [void]$sb.Append("}")
  $tmp = "$Path.tmp"
  Write-TextFile $tmp ($sb.ToString())
  if (Test-Path $Path) {
    try { Remove-Item -Force -LiteralPath $Path -ErrorAction SilentlyContinue } catch {}
  }
  Move-Item -Force -LiteralPath $tmp -Destination $Path
}

function Load-State([string]$Path) {
  if (-not (Test-Path $Path)) { return @{} }
  try {
    $obj = $script:Json.DeserializeObject((Read-TextFile $Path))
    return (ConvertTo-Hash $obj)
  } catch {
    return @{}
  }
}

function Get-CfgBool($Cfg, [string]$Key, [bool]$Default) {
  if (-not $Cfg.ContainsKey($Key)) { return $Default }
  $v = $Cfg[$Key]
  if ($null -eq $v) { return $Default }
  if ($v -is [bool]) { return [bool]$v }
  $s = ([string]$v).ToLower()
  if ($s -eq "true" -or $s -eq "1") { return $true }
  if ($s -eq "false" -or $s -eq "0") { return $false }
  return $Default
}

function Get-CfgInt($Cfg, [string]$Key, [int]$Default) {
  if (-not $Cfg.ContainsKey($Key)) { return $Default }
  try { return [int]$Cfg[$Key] } catch { return $Default }
}

function Http-GetText([string]$Url, [string]$GateKey, [int]$TimeoutMs) {
  $req = [System.Net.HttpWebRequest]::Create($Url)
  $req.Method = "GET"
  $req.Timeout = $TimeoutMs
  $req.ReadWriteTimeout = $TimeoutMs
  if ($GateKey) { $req.Headers.Add("X-ATE-Gate-Key", $GateKey) }
  $resp = $req.GetResponse()
  try {
    $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
    try { return $reader.ReadToEnd() } finally { $reader.Close() }
  } finally {
    $resp.Close()
  }
}

function Test-EmsPing($Cfg) {
  $base = ([string]$Cfg["ems_base"]).TrimEnd("/")
  $url = $base + "/api/ate-machine/ping"
  try {
    $text = Http-GetText $url ([string]$Cfg["gate_key"]) 15000
    return @{ ok = $true; detail = $text }
  } catch {
    return @{ ok = $false; detail = $_.Exception.Message }
  }
}

function Push-OneFile($Cfg, [string]$Full, [string]$Rel, [double]$Mtime) {
  $base = ([string]$Cfg["ems_base"]).TrimEnd("/")
  $url = $base + "/api/ate-machine/push"
  $boundary = "----EMSAteBoundary7MA4YWxkTrZu0gW"
  try {
    $fileBytes = [System.IO.File]::ReadAllBytes($Full)
  } catch {
    # Test software may lock the file; retry next round
    return @{ ok = $false; detail = "file_busy: " + $_.Exception.Message; busy = $true }
  }
  if ($fileBytes.Length -eq 0) { return @{ ok = $false; detail = "empty"; busy = $true } }

  $enc = [System.Text.Encoding]::UTF8
  $nl = "`r`n"
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append("--$boundary$nl")
  [void]$sb.Append("Content-Disposition: form-data; name=`"machine_id`"$nl$nl")
  [void]$sb.Append(([string]$Cfg["machine_id"]) + $nl)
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
    $req.Headers.Add("X-ATE-Gate-Key", [string]$Cfg["gate_key"])
    $req.ContentLength = $body.Length
    $stream = $req.GetRequestStream()
    $stream.Write($body, 0, $body.Length)
    $stream.Close()
    $resp = $req.GetResponse()
    $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
    $text = $reader.ReadToEnd()
    $reader.Close()
    $resp.Close()
    $n = [Math]::Min(300, $text.Length)
    return @{ ok = $true; detail = $text.Substring(0, $n); busy = $false }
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
    $n = [Math]::Min(300, $msg.Length)
    return @{ ok = $false; detail = $msg.Substring(0, $n); busy = $false }
  } catch {
    return @{ ok = $false; detail = $_.Exception.Message; busy = $false }
  }
}

function New-StateEntry([double]$Mtime, [int64]$Size, [bool]$Ok) {
  $e = @{}
  $e["mtime"] = [double]$Mtime
  $e["size"] = [int64]$Size
  $e["ok"] = [bool]$Ok
  $e["at"] = [string](Get-Date -Format "yyyy-MM-ddTHH:mm:ss")
  return $e
}

function Scan-Once($Cfg, $State, [string]$LogFile) {
  $watch = [string]$Cfg["watch_dir"]
  if (-not (Test-Path -LiteralPath $watch)) {
    Write-Log "watch_dir missing: $watch" $LogFile
    return $State
  }
  $suffixes = @(".csv", ".txt", ".xlsx", ".xlsm", ".xls")
  if ($Cfg["suffixes"]) {
    $suffixes = @()
    foreach ($s in @($Cfg["suffixes"])) { $suffixes += [string]$s }
  }
  $pathContains = @()
  if ($Cfg["path_contains"]) {
    foreach ($p in @($Cfg["path_contains"])) { $pathContains += [string]$p }
  }
  $onlyToday = Get-CfgBool $Cfg "only_today" $false
  $maxNew = Get-CfgInt $Cfg "max_upload_per_round" 0
  $dayStart = (Get-Date).Date

  $uploaded = 0; $already = 0; $failed = 0; $busy = 0
  $all = @(Get-ChildItem -LiteralPath $watch -Recurse -ErrorAction SilentlyContinue | Where-Object { -not $_.PSIsContainer })
  $files = @($all | Where-Object {
      $ext = $_.Extension.ToLower()
      if ($suffixes -notcontains $ext) { return $false }
      if ($pathContains.Count -gt 0) {
        $hit = $false
        foreach ($p in $pathContains) {
          if ($_.FullName -like ("*{0}*" -f $p)) { $hit = $true; break }
        }
        if (-not $hit) { return $false }
      }
      if ($onlyToday -and $_.LastWriteTime -lt $dayStart) { return $false }
      $true
    } | Sort-Object LastWriteTime -Descending)

  Write-Log ("scan found={0} under {1} only_today={2}" -f $files.Count, $watch, $onlyToday) $LogFile

  $epoch = [DateTime]::Parse("1970-01-01T00:00:00Z").ToUniversalTime()
  foreach ($f in $files) {
    if ($maxNew -gt 0 -and $uploaded -ge $maxNew) { break }
    $full = $f.FullName
    $rel = $full.Substring($watch.TrimEnd("\").Length).TrimStart("\").Replace("\", "/")
    $mtimeF = [double]($f.LastWriteTimeUtc - $epoch).TotalSeconds
    $size = [int64]$f.Length
    $prev = $null
    if ($State.ContainsKey($rel)) { $prev = $State[$rel] }
    $prevOk = $false
    $prevM = 0.0
    $prevS = [int64](-1)
    if ($prev -ne $null) {
      try { $prevOk = [bool]$prev["ok"] } catch {}
      try { $prevM = [double]$prev["mtime"] } catch {}
      try { $prevS = [int64]$prev["size"] } catch {}
    }
    if ($prevOk -and ([Math]::Abs($prevM - $mtimeF) -lt 1) -and ($prevS -eq $size)) {
      $already++
      continue
    }
    $r = Push-OneFile $Cfg $full $rel $mtimeF
    if ($r["busy"]) {
      $busy++
      Write-Log ("BUSY skip {0} {1}" -f $rel, $r["detail"]) $LogFile
      continue
    }
    $ok = [bool]$r["ok"]
    $State[$rel] = New-StateEntry $mtimeF $size $ok
    if ($ok) {
      $uploaded++
      Write-Log ("OK {0} {1}" -f $rel, $r["detail"]) $LogFile
    } else {
      $failed++
      Write-Log ("FAIL {0} {1}" -f $rel, $r["detail"]) $LogFile
    }
    Start-Sleep -Milliseconds 80
  }
  Write-Log ("round new_upload={0} failed={1} already_pushed={2} busy={3}" -f $uploaded, $failed, $already, $busy) $LogFile
  return $State
}

# ---- main ----
try {
  $Cfg = Load-JsonFile $CfgPath
} catch {
  Write-Host ("config error: " + $_.Exception.Message)
  Start-Sleep -Seconds 8
  exit 1
}

$LogFile = if ($Cfg["log_file"]) { [string]$Cfg["log_file"] } else { "E:\ate_agent_a061.log" }
$StatePath = if ($Cfg["state_file"]) { [string]$Cfg["state_file"] } else { "E:\ate_agent_a061_state.json" }
$Interval = Get-CfgInt $Cfg "interval_sec" 30
if ($Interval -lt 10) { $Interval = 10 }

$ot = Get-CfgBool $Cfg "only_today" $false
Write-Log ("agent_ver=win7-20261130c (no Serialize)") $LogFile
Write-Log ("agent start ems={0} machine={1} customer={2} watch={3} interval={4}s only_today={5} ps={6}" -f `
  $Cfg["ems_base"], $Cfg["machine_id"], $Cfg["customer"], $Cfg["watch_dir"], $Interval, $ot, $PSVersionTable.PSVersion) $LogFile

$ping = Test-EmsPing $Cfg
if ($ping["ok"]) {
  Write-Log ("ping ok {0}" -f $ping["detail"]) $LogFile
} else {
  Write-Log ("ping FAIL {0} (will keep retrying)" -f $ping["detail"]) $LogFile
}

$State = Load-State $StatePath
while ($true) {
  try {
    $State = Scan-Once $Cfg $State $LogFile
  } catch {
    Write-Log ("ERROR scan {0}" -f $_.Exception.Message) $LogFile
  }
  try {
    Save-State $StatePath $State
  } catch {
    Write-Log ("ERROR save_state {0}" -f $_.Exception.Message) $LogFile
    # drop bad state entries rather than exit
    try { $State = @{} } catch {}
  }
  Start-Sleep -Seconds $Interval
}
