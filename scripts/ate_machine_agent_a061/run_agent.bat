@echo off
cd /d "%~dp0"
title ATE-EMS-Agent-A061
echo Starting A061 ATE agent (Win7 OK)...
echo Config: config.json
echo Log: E:\ate_agent_a061.log
echo Keep this window open. Close only when stopping agent.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ate_agent.ps1"
set ERR=%ERRORLEVEL%
echo.
echo Agent exited code=%ERR%. See E:\ate_agent_a061.log
pause
