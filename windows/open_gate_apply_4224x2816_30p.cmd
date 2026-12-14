@echo off
rem ZV-E1 (firmware 2.02): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
rem Apply the 29.97p (30p) 4224x2816 Open Gate union state (23.98p + 29.97p NTSC, normal + SteadyShot Active; pass --rate300 or --no-meta as needed).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" apply4224-30 %*
echo.
pause
