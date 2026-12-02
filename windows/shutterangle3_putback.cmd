@echo off
rem ZV-E1 (firmware 2.02): put back Shutter Angle (shutterangle3_zv_v1, u38). Restores 14 hooks first, then the cave.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" shutterangle3-putback %*
echo.
pause
