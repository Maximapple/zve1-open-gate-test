@echo off
rem ZV-E1 (firmware 2.02): apply Custom MR during S1/S2 Half-Press (custom_mr_s1s2_zv_v1, contrib/zv-e1/custom_mr_s1s2). OFFLINE-EMULATED ONLY.
rem WRITES into the camera's volatile appFw.so memory only (0 B BK4/Backup writes). A cold boot (battery out for 10 seconds) returns it to stock. Put back with custom_mr_s1s2_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" custom-mr-s1s2 %*
echo.
pause
