@echo off
rem ZV-E1 (firmware 2.02): apply FX2-style AWB Priority Tuning (awb_fx2_zv_v1, contrib/zv-e1/awb_fx2). OFFLINE-EMULATED ONLY.
rem WRITES into the camera's volatile coprocessor RAM only (0 B cave, 0 B BK4/Backup writes). A cold boot (battery out for 10 seconds) returns it to stock. Put back with awb_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" awb %*
echo.
pause
