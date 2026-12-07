@echo off
rem ZV-E1 (firmware 2.02): read-only check of FX2-style AWB Priority Tuning (awb_fx2_zv_v1, contrib/zv-e1/awb_fx2). OFFLINE-EMULATED ONLY.
rem Writes nothing to camera memory, firmware, or settings.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" awb-check %*
echo.
pause
