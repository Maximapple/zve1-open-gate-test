@echo off
rem ZV-E1 (firmware 2.02): read-only check of 1920x1280 50p/59.94p 3:2 Open Gate (fhd60_3x2_zv_v1, contrib/zv-e1/fhd60_3x2). OFFLINE-EMULATED ONLY.
rem Writes nothing to camera memory, firmware, or settings.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" fhd60-3x2-check %*
echo.
pause
