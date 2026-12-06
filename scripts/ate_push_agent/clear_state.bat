@echo off
cd /d "%~dp0"
echo Clear push state so files can re-upload.
echo Close Agent window first, then press any key.
pause
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0clear_state.ps1"
echo Done. Run run_agent.bat again.
pause
