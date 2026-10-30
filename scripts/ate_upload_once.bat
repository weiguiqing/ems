@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM 单次：整个 D:\TestData -> 共享（用于验证）

set "SRC=D:\TestData"
set "DST=\\192.168.0.10\测试维修\ATE测试报告"

echo SRC=%SRC%
echo DST=%DST%

if not exist "%SRC%" (
  echo 源目录不存在: %SRC%
  exit /b 1
)

robocopy "%SRC%" "%DST%" /E /XO /FFT /R:2 /W:5 /NP
set "RC=%ERRORLEVEL%"
echo.
echo robocopy exit=%RC%  ^(0/1=成功，^>=8=失败^)
if %RC% GEQ 8 exit /b 1
exit /b 0
