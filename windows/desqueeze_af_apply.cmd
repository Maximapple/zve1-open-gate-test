@echo off
rem ZV-E1 (firmware 2.02): De-Squeeze AF & Tracking Box Fix + HDMI r0==2 rect gate (desqueeze_af_zv_v1 in-place: d43 check, d44 gate, d46 body, d48 commit).
rem OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM writes; BKID 0x02cf1744 is never written).
rem A cold boot (battery out for 10 seconds) returns the camera to stock. Put back with desqueeze_af_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" desqueeze-af %*
echo.
pause
