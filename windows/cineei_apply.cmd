@echo off
rem ZV-E1 (firmware 2.02): Complete Cine EI suite (cineei2 + ceiiso Base-ISO fix + bkclamp3 Backup clamp). WRITES into the camera's memory (not firmware, not settings).
rem Runs all 3 read-only checks (c40, t40, i36) first before writing. Clamps Backup Log Shooting 2/3 -> 1 (stock Flexible ISO) so cold boots are safe.
rem Apply in Stills mode with Log Shooting = Off. Put back with cineei_putback (set Log Shooting = Off first) or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" cineei %*
echo.
pause
