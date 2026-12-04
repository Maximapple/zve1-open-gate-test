@echo off
rem ZV-E1 (firmware 2.02): restore the stock Focus Magnifier Bright Monitoring exclusion in appFw.so.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" brightmag-putback %*
echo.
pause
