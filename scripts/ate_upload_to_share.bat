@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM ============================================================
REM ATE 本机：整个 D:\TestData -> NAS 共享
REM 在 192.168.110.51 上运行；Win7 可用
REM ============================================================

set "SRC=D:\TestData"
set "DST=\\192.168.0.10\测试维修\ATE测试报告"
set "LOGDIR=%~dp0logs"
set "INTERVAL=60"

if not exist "%LOGDIR%" mkdir "%LOGDIR%"
set "LOG=%LOGDIR%\ate_upload_%date:~0,4%%date:~5,2%%date:~8,2%.log"

echo [%date% %time%] ATE upload ALL TestData start >> "%LOG%"
echo SRC=%SRC%
echo DST=%DST%
echo 每 %INTERVAL% 秒同步一次，勿关此窗口。日志: %LOG%

:LOOP
if not exist "%SRC%" (
  echo [%date% %time%] 源目录不存在: %SRC% >> "%LOG%"
  echo 源目录不存在: %SRC%
  goto WAIT
)

robocopy "%SRC%" "%DST%" /E /XO /FFT /R:2 /W:5 /NP /NDL /NFL /NJH /NJS >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
if %RC% GEQ 8 (
  echo [%date% %time%] robocopy 失败 code=%RC% >> "%LOG%"
  echo [%time%] 同步失败 code=%RC%
) else (
  echo [%date% %time%] ok code=%RC% >> "%LOG%"
  echo [%time%] 同步完成
)

:WAIT
timeout /t %INTERVAL% /nobreak >nul
goto LOOP
