@echo off
rem ZV-E1 (firmware 2.02): put back HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_zv_v2: h38, j17, h17).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hfr-fallback-putback %*
echo.
pause
