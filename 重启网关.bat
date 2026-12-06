@echo off
chcp 65001 >nul
cd /d "%~dp0"
title EMS 仅重启网关
echo ========================================
echo   仅重启网关 :8888（纠正上游指向）
echo   不动 AOI :8890 / API :8896
echo   机台会短暂（约几秒）连不上，然后恢复
echo ========================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restart_gateway_only.ps1"
if errorlevel 1 (
  echo 失败，查看 %%TEMP%%\ems-gateway.log.err
  pause
  exit /b 1
)
echo.
echo 完成。请刷新浏览器。
pause
