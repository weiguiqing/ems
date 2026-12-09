@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 将安装：每天 02:30 自动备份 Postgres 到 E:\EMS_DB_Backups
echo 需要管理员权限。
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0EMS\scripts\install_daily_db_backup_task.ps1" -BackupRoot "E:\EMS_DB_Backups" -KeepDays 14 -Time "02:30"
echo.
pause
