@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
rem Copyright (C) 2026 itsAllexB (contributor; see NOTICE)
rem Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
rem For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
rem never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
set "VERSION=1.0"
title ZV-E1 open gate apply - kit %VERSION%
echo ==== ZV-E1 open gate apply, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 2d11fb31ad8aa0c5ce15a96b600b2fc1) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
rem ZV-E1 (firmware 2.02): apply the default state: 3840x2560 open gate, file headers 3840x2560 (no remux needed), the screen at 3:2 and the C2 preview cycle (six steps in one USB connection, the first one the raw write buffer; --movie-check adds the read-only session in movie mode).
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
rem Extra options are passed on, e.g.  --no-meta  --dry-run. Cold boot with the battery out before running, and set Proxy Recording to Off.
rem The power switch alone can leave the encoder side at 2560 (a 4K clip then came out 3840x2560, 16:9 picture letterboxed): pull the battery before normal 4K.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" apply %*
echo.
pause
