@echo off
rem ZV-E1 (firmware 2.02): apply 1920x1280 50p/59.94p 3:2 Open Gate (fhd60_3x2_zv_v1, contrib/zv-e1/fhd60_3x2). OFFLINE-EMULATED ONLY.
rem WRITES into the camera's volatile RAM only (cpapp cave @ 0xc44500, libmpr cave @ 0x675e0, av-cam, 0 B BK4/Backup writes). A cold boot returns it to stock. Put back with fhd60_3x2_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" fhd60-3x2 %*
echo.
pause
