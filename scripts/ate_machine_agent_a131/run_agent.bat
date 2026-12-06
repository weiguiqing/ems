@echo off
chcp 65001 >nul
cd /d %~dp0
title ATE-EMS-Agent-A131
echo Starting A131 ATE agent (PowerShell, no Python needed)...
echo watch_dir / ems_base are in config.json
echo Log: D:\ate_agent_a131.log
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ate_agent.ps1"
echo.
echo Agent exited. See D:\ate_agent_a131.log
pause
