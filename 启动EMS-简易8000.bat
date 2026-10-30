@echo off
chcp 65001 >nul
cd /d "%~dp0backend"
title EMS 启动 (8000)
echo ========================================
echo   EMS 简易启动（端口 8000）
echo ========================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0backend\start_ems.ps1" -Force
if errorlevel 1 (
  echo.
  echo 启动失败。日志: %%TEMP%%\ems-uvicorn.log 与 %%TEMP%%\ems-uvicorn.log.err
  pause
  exit /b 1
)
echo.
echo 本机访问: http://127.0.0.1:8000
pause
