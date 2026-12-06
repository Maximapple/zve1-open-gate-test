@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=1.0"
title ZV-E1 check readonly - kit %VERSION%
rem ZV-E1 (firmware 2.02): read-only check of the open-gate sites. Verdict READY / NOT READY.
rem READ-ONLY: nothing in the camera's memory or settings is changed. Extra options are passed on, e.g.  --dry-run  --selftest
cd /d "%~dp0"
echo ==== ZV-E1 check readonly, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
echo (ZV-E1 check readonly, kit %VERSION%, finished)
  pause
  exit /b 1
)
set /p FWV=Firmware version shown in the camera's menu (Setup, Version), e.g. 2.02:
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_run.py" check --go --firmware-shown %FWV% %*
echo.
echo The results are in windows\camera_private (newest folder). Zip that folder and send it back.
echo (ZV-E1 check readonly, kit %VERSION%, finished)
pause
