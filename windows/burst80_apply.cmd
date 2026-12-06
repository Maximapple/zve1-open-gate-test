@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=1.0"
title ZV-E1 burst80 apply - kit %VERSION%
rem ZV-E1 (firmware 2.02), stills: RAW continuous shooting at 80 ms instead of 100 ms for the Hi+ speed (the contributed design in contrib/zv-e1/burst). One PAL ZV-E1 measured 12.49 fps over 42 RAW shots.
rem WRITES into the camera's memory (a 3-word table in the coprocessor RAM; not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock. Put back with burst80_putback.
rem Independent of the open-gate states. Long bursts, heat, AF and image quality were not tested. Cold boot with the battery out before running, stills mode.
cd /d "%~dp0"
echo ==== ZV-E1 burst80 apply, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
echo (ZV-E1 burst80 apply, kit %VERSION%, finished)
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" burst80 %*
echo.
echo (ZV-E1 burst80 apply, kit %VERSION%, finished)
pause
