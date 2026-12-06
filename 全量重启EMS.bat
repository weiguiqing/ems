@echo off
chcp 65001 >nul
cd /d "%~dp0"
title EMS 全量重启
echo ========================================
echo   EMS 全量重启（会短暂断 SMTAOI）
echo   杀掉: 网关8888 + AOI8890 + API8896
echo   仅在端口卡死 / 改 AOI或网关代码时用
echo   日常改业务代码请用: 启动EMS.bat
echo ========================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_local_windows.ps1" -Force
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
