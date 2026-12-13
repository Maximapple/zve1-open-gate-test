@echo off
rem ZV-E1 (firmware 2.02): One-Button Dual Base ISO Toggle (dualbaseiso_zv_v1, q36/q37).
rem OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
rem WRITES into the camera's RAM only (not firmware, not NVRAM settings).
rem Press Trash/Delete or Switch Base ISO custom key in Movie mode (non-Cine-EI) to toggle 800 <-> 12800.
rem Put back with dualbaseiso_putback or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" dualbaseiso %*
echo.
pause
