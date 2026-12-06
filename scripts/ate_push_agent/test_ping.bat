@echo off
cd /d "%~dp0"
echo Testing EMS ATE gate...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0test_ping.ps1"
echo.
if errorlevel 1 (
  echo Ping FAILED. Check network and config.json
) else (
  echo Ping OK. Run run_agent.bat
)
pause
