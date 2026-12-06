@echo off
chcp 936 >nul
cd /d "%~dp0"
set "EMS_PUBLIC_URL=http://192.168.110.236:8888"
set "EMS_LABEL_PRINTER=TSC TE344"
set "EMS_LABEL_SCALE=0.98"
set "EMS_LABEL_OFFSET_X_MM=0"
set "EMS_LABEL_OFFSET_Y_MM=0"
set "EMS_LABEL_NAME="
set "EMS_LABEL_STATION_ID="
if exist "%~dp0local_printer.txt" set /p EMS_LABEL_PRINTER=<"%~dp0local_printer.txt"
if exist "%~dp0local_label_name.txt" set /p EMS_LABEL_NAME=<"%~dp0local_label_name.txt"
if exist "%~dp0local_station_id.txt" set /p EMS_LABEL_STATION_ID=<"%~dp0local_station_id.txt"
for /f "tokens=* delims= " %%A in ("%EMS_LABEL_STATION_ID%") do set "EMS_LABEL_STATION_ID=%%A"
for /f "tokens=* delims= " %%A in ("%EMS_LABEL_PRINTER%") do set "EMS_LABEL_PRINTER=%%A"
if not defined EMS_LABEL_STATION_ID goto NO_STATION
if "%EMS_LABEL_STATION_ID%"=="" goto NO_STATION
echo ============================================
echo  EMS Label Print Agent
echo  Station: %EMS_LABEL_STATION_ID%
echo  Printer: %EMS_LABEL_PRINTER%
echo  Label name: %EMS_LABEL_NAME%
echo  Only prints THIS PC jobs
echo  Keep this window OPEN
echo  Change station: set_station.bat
echo  Change printer: set_printer.bat
echo ============================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0label_print_agent.ps1"
echo.
echo Agent stopped.
pause
exit /b 0

:NO_STATION
echo.
echo [!] 还没设本机工位号。
echo     请先运行 set_station.bat 或 改工位.bat（例如 包装1 / 包装2）。
echo     浏览器包装扫码页的本机工位必须写成一样。
echo.
pause
exit /b 1
