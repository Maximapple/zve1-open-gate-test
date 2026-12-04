@echo off
rem ZV-E1 (firmware 2.02, offline-emulated only): put the Video NR native menu, Custom Key, and 2560p playback classifier (nrmenu_apply) back to stock in RAM. A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" nrmenu-putback %*
echo.
pause
