@echo off
chcp 936 >nul
cd /d "%~dp0"
echo ============================================
echo  Set packing station = LOGIN USERNAME ONLY
echo  Example: 61251
echo  DO NOT type: name (61251)
echo ============================================
set "SID="
set /p SID=Login username: 
if not defined SID goto CANCEL
if "%SID%"=="" goto CANCEL
> "%~dp0local_station_id.txt" echo %SID%
echo Saved: %SID%
echo Restart START.bat
pause
exit /b 0

:CANCEL
echo Cancelled.
pause
exit /b 1
