@echo off
chcp 65001 >nul
REM 装箱工位 Chrome：调用 window.print() 时自动出纸（跳过点「打印」）
REM 请先把「TSC TE344」设为 Windows 默认打印机
set URL=http://192.168.110.236:8888/production/fg-receipt?category=board
set CHROME=
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe
if "%CHROME%"=="" (
  echo 未找到 Chrome
  pause
  exit /b 1
)
start "" "%CHROME%" --kiosk-printing --disable-print-preview=false "%URL%"
