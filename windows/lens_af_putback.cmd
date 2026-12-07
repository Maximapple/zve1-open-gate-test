@echo off
rem ZV-E1 (firmware 2.02): put 3rd-Party Lens AF Compatibility Filter Bypass (lens_af_apply) back to stock. WRITES into the camera's volatile memory (not firmware, not settings).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" lens-af-putback %*
echo.
pause
