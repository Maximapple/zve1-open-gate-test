@echo off
rem ZV-E1 (firmware 2.02): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
rem Apply the 29.97p (30p) 3840x2560 Open Gate union state (23.98p + 29.97p NTSC, normal + SteadyShot Active; Long-GOP + optional --si / --no-meta).
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" apply30 %*
echo.
pause
