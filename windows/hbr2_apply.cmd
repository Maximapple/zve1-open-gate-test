@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
rem Copyright (C) 2026 Maximapple (contributor; see NOTICE)
set "VERSION=1.2"
title ZV-E1 hbr2 apply - kit %VERSION%
echo ==== ZV-E1 hbr2 apply, kit %VERSION% ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
echo Use a V60/V90 SD card for sustained 240-450 Mbps writes.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hbr2 %*
echo.
pause
