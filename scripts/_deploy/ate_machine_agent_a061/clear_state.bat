@echo off
cd /d "%~dp0"
echo Delete push state so today files can re-upload.
echo Close Agent window first, then press any key.
pause
if exist "E:\ate_agent_a061_state.json" del /f /q "E:\ate_agent_a061_state.json"
if exist "E:\ate_agent_a061_state.json.tmp" del /f /q "E:\ate_agent_a061_state.json.tmp"
echo Done. Run run_agent.bat again.
pause
