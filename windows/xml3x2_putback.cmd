@echo off
rem ZV-E1 (firmware 2.02): put back the scoped 3:2 XML sidecar + AVC level fix (xml3x2_zv_v1). Restores hook first, then AVC level and cave (x38).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" xml3x2-putback %*
echo.
pause
