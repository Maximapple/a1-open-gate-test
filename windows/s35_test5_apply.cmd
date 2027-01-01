@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
rem Part of the A1 open gate test kit, https://github.com/ArcaneLantern/a1-open-gate-test; terms and credits in NOTICE.
rem For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
rem never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
set "VERSION=0.15"
title A1 S35 test5 bottom band - kit %VERSION%
echo ==== A1 S35 test5 bottom band, kit %VERSION% ====
echo A1 open gate test kit %VERSION% (build 86802298653fafd3e43fc7a90bc9437a) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
rem A1 (firmware 4.00): S35 TEST 5 diagnostic v3 (s35t5_a1_v3 / Y5; cold boot, tripod, APS-C S35 Shooting ON, SteadyShot OFF, AVOID 59.94p/50p): 3840-row S35 readout with stock 5784x3264 -> 4336x2438 -> 3840x2160 stage shifted +600 rows down (lead=8, by=956, A=1037, B=969, stock AF 1399, ZafSgcTable +0xb4=4344, hw[0x1454]>>16 kept at stock 479, stock 1/1). OFFLINE-EMULATED ONLY - HAS NOT RUN ON A CAMERA YET. Ends with the read-only Movie check.
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; a sleep or the power switch undoes only a part of it (seen on an A1 II).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a1_apply.py" test5 --s35 %*
echo.
pause
