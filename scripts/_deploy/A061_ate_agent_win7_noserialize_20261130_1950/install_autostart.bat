@echo off
REM Create a Windows scheduled task to start A061 ATE agent at logon.
cd /d %~dp0
set TASK=EMS_ATE_A061_Agent
set BAT=%~dp0run_agent.bat

schtasks /Create /TN "%TASK%" /TR "\"%BAT%\"" /SC ONLOGON /RL HIGHEST /F
if %ERRORLEVEL% NEQ 0 (
  echo Failed to create task. Run this bat as Administrator.
  pause
  exit /b 1
)
echo OK: scheduled task "%TASK%" created.
echo Start now? 
schtasks /Run /TN "%TASK%"
pause
