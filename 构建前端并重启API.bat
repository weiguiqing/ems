@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 构建前端并重启 API
echo ========================================
echo   npm build → backend\static\vue
echo   然后仅重启 API（SMTAOI 不断）
echo ========================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build_frontend_and_restart_api.ps1"
if errorlevel 1 (
  echo.
  echo 失败。
  pause
  exit /b 1
)
echo.
echo 完成。前端已进 static\vue，API 已刷新。
pause
