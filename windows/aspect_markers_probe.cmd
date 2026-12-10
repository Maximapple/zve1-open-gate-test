@echo off
rem ZV-E1 (firmware 2.02): read-only CT6 probe for 16-Ratio Aspect Markers (am36, contrib/zv-e1/ro_probes). OFFLINE-EMULATED ONLY.
rem ZERO camera writes (/dev/mem O_RDONLY only); writes only its result file on the camera RAM disk.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" aspect-markers-probe %*
echo.
pause
