@echo off
rem ZV-E1 (firmware 2.02): Higher Bitrates (hbr_zv_v1, e19). WRITES into the camera's memory (not firmware, not settings).
rem Raises 27 4K Long-GOP movie profiles to 200 / 300 Mbps (108 av-cam.bin data sites, 0 code sites). Works standalone or on top of 3840x2560 open gate (M19).
rem Put back with hbr_putback or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hbr %*
echo.
pause
