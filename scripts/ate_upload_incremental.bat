@echo off
REM EMS ATE upload (Win7). Encoding=GBK. Keep long folder names (not 8.3).
chcp 936 >nul
setlocal EnableExtensions EnableDelayedExpansion

set "SRC=D:\TestData"
set "DST=\\192.168.0.10\²âÊÔÎ¬ÐÞ\ATE²âÊÔ±¨¸æ"
set "LOG=D:\ate_upload.log"

echo ===== %date% %time% =====>>"%LOG%"
if not exist "%SRC%\" (
  echo FAIL no %SRC%>>"%LOG%"
  exit /b 1
)

set "FAIL=0"

REM Copy each top-level folder by long name (%%~nxD), never by 8.3 short name.
for /d %%D in ("%SRC%\*") do (
  set "LONG=%%~nxD"
  set "SHORT="
  for %%P in ("%%~sD") do set "SHORT=%%~nxP"
  echo COPY long=!LONG! short=!SHORT!>>"%LOG%"
  robocopy "%%~fD" "%DST%\!LONG!" /E /XO /FFT /R:2 /W:5 /NP /NDL /NFL /COPY:DAT /DCOPY:T >>"%LOG%" 2>&1
  if errorlevel 8 set "FAIL=1"

  REM Old share folder left as 8.3 (e.g. FY32JH~H): merge into long name, then delete short.
  if defined SHORT if /I not "!SHORT!"=="!LONG!" (
    if exist "%DST%\!SHORT!\" (
      echo ALIGN !SHORT! -^> !LONG!>>"%LOG%"
      if not exist "%DST%\!LONG!\" mkdir "%DST%\!LONG!" >>"%LOG%" 2>&1
      robocopy "%DST%\!SHORT!" "%DST%\!LONG!" /E /XO /FFT /R:2 /W:5 /NP /NDL /NFL /COPY:DAT /DCOPY:T >>"%LOG%" 2>&1
      rd /s /q "%DST%\!SHORT!" >>"%LOG%" 2>&1
    )
  )
)

REM Root-level report files only (no /S /E => no subtree).
robocopy "%SRC%" "%DST%" *.txt *.xlsx *.xls *.csv *.xlsm /XO /FFT /R:2 /W:5 /NP /NDL /NFL /COPY:DAT >>"%LOG%" 2>&1
if errorlevel 8 set "FAIL=1"

if "!FAIL!"=="1" (
  echo FAIL %date% %time%>>"%LOG%"
  exit /b 1
)
echo OK %date% %time%>>"%LOG%"
exit /b 0
