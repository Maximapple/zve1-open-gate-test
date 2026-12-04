@echo off
rem ZV-E1 (firmware 2.02): put back the 1.7x / 1.8x Anamorphic De-Squeeze Ratios (anamorphic_17_18x_zv_v1: d48). OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE.
rem 100% volatile RAM-only. A cold boot (battery out for 10 seconds) also returns the camera to stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" anamorphic-17-18x-putback %*
echo.
pause
