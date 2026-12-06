@echo off
chcp 65001 >nul
cd /d %~dp0
echo Testing EMS ATE gate (Win7 OK)...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0test_ping.ps1"
echo.
if errorlevel 1 (
  echo Ping failed. Check: 1) ping 192.168.110.236  2) config.json gate_key/ems_base
) else (
  echo Ping success. You can run run_agent.bat
)
pause
