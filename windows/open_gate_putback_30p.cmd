@echo off
rem ZV-E1 (firmware 2.02): put back the 29.97p (30p) 3840x2560 Open Gate union state (press C2 until 3:2 first; pass --si / --no-meta if applied with it).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" putback30 %*
echo.
pause
