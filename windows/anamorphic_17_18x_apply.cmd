@echo off
rem ZV-E1 (firmware 2.02): 1.7x / 1.8x Anamorphic De-Squeeze Ratios alongside 1.3x / 2.0x (anamorphic_17_18x_zv_v1: d46 check, d47 apply).
rem OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM writes; BKID 0x02cf1744 is never written).
rem A cold boot (battery out for 10 seconds) returns the camera to stock. Put back with anamorphic_17_18x_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" anamorphic-17-18x %*
echo.
pause
