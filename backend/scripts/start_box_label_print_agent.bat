@echo off
cd /d "%~dp0\.."
set EMS_PUBLIC_URL=http://192.168.110.236:8888
set EMS_LABEL_PRINTER=TSC TE344
echo ============================================
echo  EMS Label Silent Print Agent
echo  Prefer: ..\..\client_label_print\START.bat
echo ============================================
if exist "%~dp0..\..\client_label_print\START.bat" (
  call "%~dp0..\..\client_label_print\START.bat"
  exit /b %ERRORLEVEL%
)
if not exist ".\.venv\Scripts\python.exe" (
  echo ERROR: python venv not found
  echo Use folder: EMS\client_label_print\START.bat
  pause
  exit /b 1
)
".\.venv\Scripts\python.exe" ".\scripts\local_box_label_print_agent.py"
pause
