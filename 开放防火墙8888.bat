@echo off
chcp 65001 >nul
:: 需右键「以管理员身份运行」
netsh advfirewall firewall delete rule name="EMS HTTP 8888" >nul 2>&1
netsh advfirewall firewall add rule name="EMS HTTP 8888" dir=in action=allow protocol=TCP localport=8888
if errorlevel 1 (
  echo 失败：请右键本文件 → 以管理员身份运行
  pause
  exit /b 1
)
echo 已放行 TCP 8888，其它电脑可访问 http://192.168.110.236:8888
pause
