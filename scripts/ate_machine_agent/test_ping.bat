@echo off
chcp 65001 >nul
cd /d %~dp0
echo Testing EMS ATE gate...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$c=Get-Content -Raw -Encoding UTF8 '.\config.json' | ConvertFrom-Json; ^
   $url=($c.ems_base.TrimEnd('/'))+'/api/ate-machine/ping'; ^
   Write-Host ('EMS: '+$url); ^
   try { ^
     $r=Invoke-RestMethod -Uri $url -Headers @{ 'X-ATE-Gate-Key'=[string]$c.gate_key } -TimeoutSec 15; ^
     Write-Host 'RESULT: OK'; ^
     $r | ConvertTo-Json -Compress; ^
   } catch { ^
     Write-Host 'RESULT: FAIL'; ^
     Write-Host $_.Exception.Message; ^
     exit 1; ^
   }"

echo.
if errorlevel 1 (
  echo Ping failed. Check: 1) ping 192.168.110.236  2) config.json gate_key/ems_base
) else (
  echo Ping success. You can run run_agent.bat
)
pause
