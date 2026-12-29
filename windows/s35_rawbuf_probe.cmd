@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
rem Copyright (C) 2026 Maximapple (contributor; see NOTICE)
rem Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
rem For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
rem never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
set "VERSION=0.14"
title A1 S35 rawbuf probe - kit %VERSION%
echo ==== A1 S35 rawbuf probe (read-only), kit %VERSION% ====
echo A1 open gate test kit %VERSION% - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: using a camera tool is at your own risk.
rem A1 (firmware 4.00): read-only probe for Super 35 4K raw buffer & slot state (issue #5).
rem READ-ONLY: nothing in the camera's memory or settings is changed. Extra options are passed on, e.g.  --dry-run  --selftest
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
echo %* | findstr /I /C:"--dry-run" /C:"--selftest" >nul
if not errorlevel 1 (
  ".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a1_run.py" s35probe %*
  pause
  exit /b %ERRORLEVEL%
)
set /p FWV=Firmware version shown in the camera's menu (Setup, Version), e.g. 4.00:
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a1_run.py" s35probe --go --firmware-shown %FWV% %*
echo.
echo The results are in windows\camera_private (newest folder). Copy a1_report.txt or zip that folder.
pause
