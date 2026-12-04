@echo off
rem ZV-E1 (firmware 2.02, offline-emulated only, not yet tested on physical hardware): add the RAM-only "Video NR" native menu item (Stock NR / NR Off / NR+LIM Off / 3DNR Off / Spatial Off) with Custom Key binding plus 3840x2560 4K playback height acceptance. WRITES into the camera's RAM only (zero flash writes, zero settings writes).
rem A cold boot (battery out for 10 seconds) returns it to stock. Put back with nrmenu_putback.
rem The step runs its own read-only check (n36) and writes nothing unless every guard and site is as in the file.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" nrmenu %*
echo.
pause
