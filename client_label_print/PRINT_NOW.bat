@echo off
chcp 65001 >nul
cd /d "%~dp0"
set LOG=%~dp0ems_print_log.txt
echo ==== %DATE% %TIME% ==== > "%LOG%"
echo.
echo === EMS one-shot print pending labels ===
echo Log: %LOG%
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0print_now.ps1"
echo.
echo ---- log ----
type "%LOG%"
echo.
pause
