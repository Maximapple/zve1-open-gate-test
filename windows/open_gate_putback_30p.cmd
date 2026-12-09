@echo off
rem ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
rem Put back the 30p (29.97p) 3840x2560 open-gate state (O20, L17, O6, L14). Press C2 until the screen is at 3:2 first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" putback30 %*
echo.
pause
