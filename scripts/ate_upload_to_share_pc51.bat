@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM Run on ATE PC 192.168.110.51 only.
REM Prefer scheduled: copy ate_upload_incremental.bat (GBK) to D:\
REM This loop script is optional; incremental bat keeps long folder names.

set "SRC=D:\TestData"
set "DST=\\192.168.0.10\测试维修\ATE测试报告"
set "LOG=D:\ate_upload.log"
set "INTERVAL=60"

echo SRC=%SRC%
echo DST=%DST%
echo Every %INTERVAL%s. Keep this window open.
echo Log: %LOG%

:LOOP
if not exist "%SRC%" (
  echo [%date% %time%] SRC missing: %SRC%>> "%LOG%"
  echo SRC missing: %SRC%
  goto WAIT
)

robocopy "%SRC%" "%DST%" /E /XO /FFT /R:2 /W:5 /NP /NDL /NFL /NJH /NJS >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
if %RC% GEQ 8 (
  echo [%date% %time%] FAIL code=%RC%>> "%LOG%"
  echo [%time%] FAIL code=%RC%
) else (
  echo [%date% %time%] ok code=%RC%>> "%LOG%"
  echo [%time%] OK
)

:WAIT
timeout /t %INTERVAL% /nobreak >nul
goto LOOP
