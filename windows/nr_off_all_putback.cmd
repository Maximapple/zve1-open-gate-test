@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=1.0"
title ZV-E1 nr off all putback - kit %VERSION%
rem ZV-E1 (firmware 2.02): put temporal 3DNR, spatial NR and high-ISO LIM28 limiter back to stock (Z17, V17).
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
echo ==== ZV-E1 nr off all putback, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
echo (ZV-E1 nr off all putback, kit %VERSION%, finished)
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" nr-putback --nr-off --lim28-off %*
echo.
echo (ZV-E1 nr off all putback, kit %VERSION%, finished)
pause
