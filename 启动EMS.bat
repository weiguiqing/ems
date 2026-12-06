@echo off
chcp 65001 >nul
cd /d "%~dp0"
title EMS 启动
echo ========================================
echo   EMS 启动（日常用这个）
echo   - 未运行：冷启动 网关+AOI+API
echo   - 已运行：只重启 API，SMTAOI 不断
echo   目录: %CD%
echo ========================================
echo.
echo 若必须全量杀掉 AOI/网关再起，请用: 全量重启EMS.bat
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_local_windows.ps1"
if errorlevel 1 (
  echo.
  echo 启动失败。可查看日志:
  echo   %%TEMP%%\ems-gateway.log
  echo   %%TEMP%%\ems-api-uvicorn.log.err
  echo   %%TEMP%%\ems-aoi-ingest.log.err
  pause
  exit /b 1
)
echo.
echo 本机访问: http://127.0.0.1:8888
echo 若已启动成功，关闭本窗口不影响后台服务。
pause
