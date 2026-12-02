@echo off
rem ZV-E1 (firmware 2.02): put back Higher Bitrates (hbr_zv_v1, e20).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hbr-putback %*
echo.
pause
