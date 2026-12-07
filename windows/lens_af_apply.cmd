@echo off
rem ZV-E1 (firmware 2.02): apply 3rd-Party Lens AF Compatibility Filter Bypass (lens_af_bypass_zv_v1, contrib/zv-e1/lens_af_bypass). OFFLINE-EMULATED ONLY.
rem WRITES into the camera's volatile coprocessor RAM only (36 B cave @ 0xc44480 + 5 BL hooks, 0 B BK4/Backup writes). A cold boot (battery out for 10 seconds) returns it to stock. Put back with lens_af_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" lens-af %*
echo.
pause
