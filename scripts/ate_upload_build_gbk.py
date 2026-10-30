# -*- coding: utf-8 -*-
"""Generate Win7 GBK-encoded ATE upload bats (Chinese UNC paths).

Run: python ate_upload_build_gbk.py
Writes ate_upload_incremental.bat / ate_upload_hidden.vbs / setup bat.
"""
from __future__ import print_function

from pathlib import Path

HERE = Path(__file__).resolve().parent

INCREMENTAL = r"""@echo off
REM EMS ATE upload (Win7). Encoding=GBK. Keep long folder names (not 8.3).
chcp 936 >nul
setlocal EnableExtensions EnableDelayedExpansion

set "SRC=D:\TestData"
set "DST=\\192.168.0.10\测试维修\ATE测试报告"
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
"""

# WindowStyle 0 = hidden; wait True so next tick does not stack cmd windows.
HIDDEN_VBS = (
    'Set sh = CreateObject("WScript.Shell")\r\n'
    'sh.Run "cmd /c ""D:\\ate_upload_incremental.bat""", 0, True\r\n'
)

SETUP = r"""@echo off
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
"""


def main() -> None:
    out = HERE / "ate_upload_incremental.bat"
    out.write_text(INCREMENTAL.lstrip("\n"), encoding="gbk", newline="\r\n")
    print("wrote", out, "gbk", out.stat().st_size, "bytes")

    vbs = HERE / "ate_upload_hidden.vbs"
    vbs.write_bytes(HIDDEN_VBS.encode("ascii"))
    print("wrote", vbs, "ascii", vbs.stat().st_size, "bytes")

    setup = HERE / "ate_upload_setup_task_win7.bat"
    setup.write_text(SETUP.lstrip("\n"), encoding="gbk", newline="\r\n")
    print("wrote", setup, "gbk", setup.stat().st_size, "bytes")

    deploy = HERE / "_deploy_pc51_ate_upload"
    deploy.mkdir(exist_ok=True)
    for name in (
        "ate_upload_incremental.bat",
        "ate_upload_hidden.vbs",
        "ate_upload_setup_task_win7.bat",
    ):
        src = HERE / name
        dst = deploy / name
        dst.write_bytes(src.read_bytes())
        print("deploy", dst)

    readme = deploy / "请复制到51机D盘.txt"
    readme.write_text(
        "\r\n".join(
            [
                "1. 把下面 3 个文件复制到 51 机 D:\\ 覆盖旧文件：",
                "   - ate_upload_incremental.bat",
                "   - ate_upload_hidden.vbs",
                "   - ate_upload_setup_task_win7.bat（可放 D:\\ 或任意处运行）",
                "2. 在 51 上双击运行 ate_upload_setup_task_win7.bat，重建每2分钟任务（后台静默，不弹黑窗）",
                "3. 看 D:\\ate_upload.log 应出现：COPY long=FR01-2S-2.2BDRV1 V100 以及 ALIGN FY32JH~H -> ...",
                "4. 共享根目录应变成完整长名，不再是 FY32JH~H",
                "5. 确认：之后每2分钟不应再弹出 cmd 黑窗口",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print("wrote", readme)


if __name__ == "__main__":
    main()
