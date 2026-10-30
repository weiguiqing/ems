@echo off
cd /d %~dp0
title ATE-EMS-Agent
echo Starting ATE agent...
echo Edit config.json first: ems_base / gate_key / machine_id / watch_dir
echo.

where py >nul 2>&1
if %ERRORLEVEL%==0 (
  py -3 ate_agent.py
  goto END
)
where python >nul 2>&1
if %ERRORLEVEL%==0 (
  python ate_agent.py
  goto END
)
if exist "%~dp0python\python.exe" (
  "%~dp0python\python.exe" ate_agent.py
  goto END
)

echo ERROR: Python not found.
echo Install Python 3, or put embeddable Python into this folder as python\
pause
exit /b 1

:END
echo Agent exited. See D:\ate_agent.log
pause
