@echo off
chcp 65001 >nul
cd /d "%~dp0"
title EMS 仅重启 API
echo ========================================
echo   仅重启业务 API + sync（:8896）
echo   网关 :8888 / SMTAOI :8890 保持运行
echo ========================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restart_api_only.ps1"
if errorlevel 1 (
  echo.
  echo 失败。若提示网关未监听，请先运行 启动EMS.bat 冷启动。
  pause
  exit /b 1
)
echo.
echo 完成。SMTAOI 未中断。
pause
