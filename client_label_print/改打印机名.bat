@echo off
cd /d "%~dp0"
title Set Printer
echo.
echo  Open: Settings - Printers - copy the printer name
echo.
set "NAME="
set /p NAME=Printer name: 
if "%NAME%"=="" (
  echo Cancelled.
  pause
  exit /b 1
)
> "%~dp0local_printer.txt" echo %NAME%
echo.
echo Saved: %NAME%
echo Next: run START.bat
echo.
pause