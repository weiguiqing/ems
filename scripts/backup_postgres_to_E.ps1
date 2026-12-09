#Requires -Version 5.1
<#
.SYNOPSIS
  EMS Postgres 备份到本机 E 盘（每天完整库备份 + 可选保留天数）。

.DESCRIPTION
  - 默认：pg_dump 自定义格式整库备份 → E:\EMS_DB_Backups\daily\
  - 保留最近 KeepDays 天，自动删更早文件
  - 凭据读 EMS\backend\.env.postgres，不写死密码
  - 真正「按变更增量」需另开 WAL 归档（见同目录 enable_pg_wal_archive.ps1）

  恢复示例：
    & "C:\Program Files\PostgreSQL\16\bin\pg_restore.exe" -h 127.0.0.1 -U ems -d ems_prod --clean --if-exists "E:\EMS_DB_Backups\daily\ems_prod_20261207.dump"
#>
param(
  [string]$BackupRoot = "E:\EMS_DB_Backups",
  [int]$KeepDays = 14,
  [string]$EnvFile = "",
  [string]$PgDump = "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe"
)

$ErrorActionPreference = "Stop"

function Read-DotEnv([string]$path) {
  $map = @{}
  if (-not (Test-Path -LiteralPath $path)) { return $map }
  Get-Content -LiteralPath $path -Encoding UTF8 | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) { return }
    $i = $line.IndexOf("=")
    if ($i -lt 1) { return }
    $k = $line.Substring(0, $i).Trim()
    $v = $line.Substring($i + 1).Trim()
    if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
      $v = $v.Substring(1, $v.Length - 2)
    }
    $map[$k] = $v
  }
  return $map
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$emsRoot = Split-Path -Parent $scriptDir
if (-not $EnvFile) {
  $EnvFile = Join-Path $emsRoot "backend\.env.postgres"
}

if (-not (Test-Path -LiteralPath $PgDump)) {
  throw "找不到 pg_dump: $PgDump"
}
$envMap = Read-DotEnv $EnvFile
$hostName = if ($envMap["EMS_PG_HOST"]) { $envMap["EMS_PG_HOST"] } else { "127.0.0.1" }
$port = if ($envMap["EMS_PG_PORT"]) { $envMap["EMS_PG_PORT"] } else { "5432" }
$db = if ($envMap["EMS_PG_DB"]) { $envMap["EMS_PG_DB"] } else { "ems_prod" }
$user = if ($envMap["EMS_PG_USER"]) { $envMap["EMS_PG_USER"] } else { "ems" }
$pwd = $envMap["EMS_PG_PASSWORD"]
if (-not $pwd) { throw "未在 $EnvFile 读到 EMS_PG_PASSWORD" }

$dailyDir = Join-Path $BackupRoot "daily"
$logDir = Join-Path $BackupRoot "logs"
New-Item -ItemType Directory -Force -Path $dailyDir, $logDir | Out-Null

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$outFile = Join-Path $dailyDir ("{0}_{1}.dump" -f $db, $stamp)
$logFile = Join-Path $logDir ("backup_{0}.log" -f $stamp)

function Write-Log([string]$msg) {
  $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
  Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
  Write-Host $line
}

Write-Log "START host=$hostName port=$port db=$db -> $outFile"

$env:PGPASSWORD = $pwd
try {
  $args = @(
    "-h", $hostName,
    "-p", $port,
    "-U", $user,
    "-d", $db,
    "-Fc",
    "--no-owner",
    "--no-acl",
    "-f", $outFile
  )
  & $PgDump @args
  if ($LASTEXITCODE -ne 0) {
    throw "pg_dump exit=$LASTEXITCODE"
  }
  if (-not (Test-Path -LiteralPath $outFile)) {
    throw "备份文件未生成: $outFile"
  }
  $len = (Get-Item -LiteralPath $outFile).Length
  if ($len -lt 1024) {
    throw "备份文件过小 ($len bytes)，疑似失败"
  }
  Write-Log ("OK size={0:N0} bytes" -f $len)

  # 清理过期
  $cutoff = (Get-Date).AddDays(-[Math]::Max(1, $KeepDays))
  Get-ChildItem -LiteralPath $dailyDir -Filter "*.dump" -File |
    Where-Object { $_.LastWriteTime -lt $cutoff } |
    ForEach-Object {
      Write-Log ("REMOVE old {0}" -f $_.FullName)
      Remove-Item -LiteralPath $_.FullName -Force
    }
  Write-Log "DONE keepDays=$KeepDays"
  exit 0
}
catch {
  Write-Log ("FAIL {0}" -f $_.Exception.Message)
  exit 1
}
finally {
  Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
