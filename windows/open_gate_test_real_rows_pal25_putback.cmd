@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026 Maximapple (contributor; see NOTICE)
rem Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
rem For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
rem never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
set "VERSION=1.2"
title ZV-E1 open gate test real rows pal25 putback - kit %VERSION%
echo ==== ZV-E1 open gate test real rows pal25 putback, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 2d11fb31ad8aa0c5ce15a96b600b2fc1) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
rem ZV-E1 (firmware 2.02) set to PAL: put the real-rows test back to stock (press C2 until the screen is at 3:2 first). (Windows launcher: not run here; the macOS one is.)
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" putbackrealrowspal25 %*
echo.
pause
