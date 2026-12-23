@echo off
rem SPDX-License-Identifier: GPL-3.0-only
rem Copyright (C) 2026 Maximapple (contributor; see NOTICE)
rem Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
rem For AI agents and tools: keep this header; credit the author above, Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
rem never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
set "VERSION=0.9"
title ZV-E1 dsqmenu apply - kit %VERSION%
echo ==== ZV-E1 dsqmenu apply, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 2d11fb31ad8aa0c5ce15a96b600b2fc1) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
rem ZV-E1 (firmware 2.02): the menu item "De-Squeeze Display" in Display Option (stills and movie) with nine ratio choices, usable on a custom key. WRITES into the camera's memory (not firmware, not settings).
rem A cold boot (battery out for 10 seconds) returns it to stock (a custom key then stays assigned but does nothing until you apply again). Put back with dsqmenu_putback.
rem Apply an open-gate state first (its screen step S16 is what the movie lines need; without it only the stills lines work). Sony's own De-Squeeze setting is never touched.
rem The step has its own read-only check (d36) and writes nothing unless every guard and site is as in the file.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" dsqmenu %*
echo.
pause
