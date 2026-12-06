@echo off
chcp 65001 >nul
cd /d %~dp0
echo.
echo 将清除「今天」已推送标记，强制重推今天的报告。
echo 请先关掉正在运行的 ATE-EMS-Agent 窗口，再继续。
pause
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0reset_today_state.ps1"
echo.
pause
