@echo off
title ZV-E1 Aspect Markers Apply
rem Sony ZV-E1 (firmware 2.02): unlock 16:9 Aspect Marker (val=15) for full 16-ratio parity (AB37 clamp + AS37).
rem Variable Shutter (HIGH_RES_SS) is already 100%% enabled in stock ZV-E1 2.02 firmware.
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== ZV-E1 Aspect Markers Apply (16 ratios, RAM-only) ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" aspect-markers %*
echo.
pause
