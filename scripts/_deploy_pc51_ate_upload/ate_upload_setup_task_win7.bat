@echo off
chcp 936 >nul
echo Creating task EMS_ATE_Upload every 2 minutes (hidden, no cmd popup)...
if not exist D:\ate_upload_incremental.bat (
  echo Missing D:\ate_upload_incremental.bat
  echo Copy ate_upload_incremental.bat to D:\ first
  pause
  exit /b 1
)
if not exist D:\ate_upload_hidden.vbs (
  echo Missing D:\ate_upload_hidden.vbs
  echo Copy ate_upload_hidden.vbs to D:\ first
  pause
  exit /b 1
)
schtasks /Delete /TN EMS_ATE_Upload /F >nul 2>&1
schtasks /Create /TN EMS_ATE_Upload /TR "wscript.exe //B //Nologo D:\ate_upload_hidden.vbs" /SC MINUTE /MO 2 /F
if errorlevel 1 (
  echo Create task failed
  pause
  exit /b 1
)
schtasks /Run /TN EMS_ATE_Upload
echo OK. Task running hidden. Check D:\ate_upload.log for COPY long=... and OK
echo No cmd window should pop up every 2 minutes.
pause
