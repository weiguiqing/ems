@echo off
cd /d "%~dp0"
title ATE-EMS-Push-Agent
echo Starting ATE push agent (Win7 OK, universal)...
echo Edit config.json first: machine_id / customer / watch_dir
echo Log path is in config.json - log_file
echo Keep this window open.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ate_agent.ps1"
echo.
echo Agent exited. See log_file in config.json
pause
