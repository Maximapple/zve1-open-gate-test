@echo off
rem ZV-E1 (firmware 2.02): restore stock non-InfoLITHIUM battery % suppression and caution checks (appFw.so).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" battpct-putback %*
echo.
pause
