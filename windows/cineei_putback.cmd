@echo off
rem ZV-E1 (firmware 2.02): put back Complete Cine EI suite (bkclamp3 + ceiiso + cineei2: i38, t42, c42). Set Log Shooting = Off first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" cineei-putback %*
echo.
pause
