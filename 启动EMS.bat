@echo off
chcp 65001 >nul
cd /d "%~dp0"
title EMS 启动
echo ========================================
echo   EMS 启动中（端口 8888，不依赖 Cursor）
echo   目录: %CD%
echo ========================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_local_windows.ps1" -Force
if errorlevel 1 (
  echo.
  echo 启动失败。可查看日志:
  echo   %%TEMP%%\ems-gateway.log
  echo   %%TEMP%%\ems-api-uvicorn.log.err
  pause
  exit /b 1
)
echo.
echo 本机访问: http://127.0.0.1:8888
echo 若已启动成功，关闭本窗口不影响后台服务。
pause
