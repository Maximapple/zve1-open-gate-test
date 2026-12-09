@echo off
rem ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
rem Put back the 30p (29.97p) 4224x2816 open-gate state (W20, K17, W6, N17, L14). Press C2 until the screen is at 3:2 first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" putback4224-30 %*
echo.
pause
