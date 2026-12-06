@echo off
chcp 65001 >nul
cd /d %~dp0
title ATE-EMS-Agent-A061
echo Starting A061 ATE agent (Win7 / PowerShell 2 OK)...
echo watch_dir / ems_base are in config.json
echo Log: E:\ate_agent_a061.log
echo.

REM Win7 自带 PowerShell 2；本脚本已兼容，不依赖 ConvertFrom-Json
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ate_agent.ps1"
if errorlevel 1 (
  echo.
  echo PowerShell failed. Trying Python fallback...
  where python >nul 2>&1
  if errorlevel 1 (
    echo No python found. Please copy updated ate_agent.ps1 from EMS deploy package.
  ) else (
    python "%~dp0ate_agent.py"
  )
)
echo.
echo Agent exited. See E:\ate_agent_a061.log
pause
