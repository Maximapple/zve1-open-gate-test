@echo off
rem ZV-E1 (firmware 2.02): put back the De-Squeeze AF & Tracking Box Fix (desqueeze_af_zv_v1 in-place: d49 commit -> d47 body -> d45 gate). OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE.
rem 100% volatile RAM-only. A cold boot (battery out for 10 seconds) also returns the camera to stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" desqueeze-af-putback %*
echo.
pause
