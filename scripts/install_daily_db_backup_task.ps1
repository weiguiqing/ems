#Requires -Version 5.1
<#
.SYNOPSIS
  安装「每天本地 E 盘数据库备份」计划任务。
#>
param(
  [string]$TaskName = "EMS_Postgres_Daily_Backup_E",
  [string]$Time = "02:30",
  [string]$BackupRoot = "E:\EMS_DB_Backups",
  [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backupPs1 = Join-Path $scriptDir "backup_postgres_to_E.ps1"
if (-not (Test-Path -LiteralPath $backupPs1)) {
  throw "缺少脚本: $backupPs1"
}

New-Item -ItemType Directory -Force -Path $BackupRoot, (Join-Path $BackupRoot "daily"), (Join-Path $BackupRoot "logs") | Out-Null

# 先跑一次验证
Write-Host "=== 立即试跑一次备份 ==="
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $backupPs1 -BackupRoot $BackupRoot -KeepDays $KeepDays
if ($LASTEXITCODE -ne 0) {
  throw "试跑备份失败，未安装计划任务"
}

$arg = "-NoProfile -ExecutionPolicy Bypass -File `"$backupPs1`" -BackupRoot `"$BackupRoot`" -KeepDays $KeepDays"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
# 用当前用户；若需开机无人值守可改为 SYSTEM（需管理员）
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue

$registered = $false
foreach ($level in @("Limited", "Highest")) {
  try {
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel $level
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    $registered = $true
    Write-Host "计划任务注册成功 (RunLevel=$level)"
    break
  } catch {
    Write-Host "RunLevel=$level 失败: $($_.Exception.Message)"
  }
}

if (-not $registered) {
  # 回退 schtasks（不要求 Highest）
  $tn = $TaskName
  cmd /c "schtasks /Delete /TN `"$tn`" /F" | Out-Null
  cmd /c "schtasks /Create /TN `"$tn`" /SC DAILY /ST $Time /RL LIMITED /F /TR `"powershell.exe $arg`""
  if ($LASTEXITCODE -ne 0) {
    throw @"
计划任务注册失败（当前用户无权限）。请右键「安装每日数据库备份-管理员运行.bat」选「以管理员身份运行」一次。
备份脚本本身已可用，也可手动执行：
  powershell -File `"$backupPs1`"
"@
  }
  Write-Host "已用 schtasks 注册"
}

Write-Host "=== 已安装计划任务 ==="
Write-Host "名称: $TaskName"
Write-Host "时间: 每天 $Time"
Write-Host "目录: $BackupRoot\daily"
Write-Host "保留: $KeepDays 天"
Write-Host "说明: 每天是一份完整库备份（可单独恢复当天）。真正按变更的增量需另开 WAL 归档。"
try {
  Get-ScheduledTask -TaskName $TaskName | Format-List TaskName, State
  Get-ScheduledTaskInfo -TaskName $TaskName | Format-List LastRunTime, NextRunTime, LastTaskResult
} catch {
  schtasks /Query /TN $TaskName /FO LIST /V | Select-String -Pattern "TaskName|Status|Next Run|Last Run"
}
