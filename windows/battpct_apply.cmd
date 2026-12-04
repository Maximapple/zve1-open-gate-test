@echo off
rem ZV-E1 (firmware 2.02): unlock third-party battery % and skip repeated #0x430 cautions (appFw.so, volatile RAM only).
rem Offline-emulated only (not yet tested on physical hardware). Cold boot (battery out 10s) restores stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" battpct %*
echo.
pause
