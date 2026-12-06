@echo off
cd /d "%~dp0"
title Set Label Name
echo.
echo  This sets the COMPANY NAME printed on the top of the label.
echo  Example: Huizhou Jinglichuang Electronic Technology Co., Ltd.
echo  Or Chinese company name as shown on label.
echo.
set "NAME="
set /p NAME=Label company name: 
if "%NAME%"=="" (
  echo Cancelled.
  pause
  exit /b 1
)
> "%~dp0local_label_name.txt" echo %NAME%
echo.
echo Saved: %NAME%
echo Restart START.bat to take effect on next print.
echo.
pause