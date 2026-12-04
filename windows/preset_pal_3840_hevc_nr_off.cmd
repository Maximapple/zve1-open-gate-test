@echo off
rem ZV-E1 (firmware 2.02): one-click preset — PAL 25p 3840x2560 Open Gate + HEVC 10-bit + NR Off.
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out 10s) restores stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" applypal25 --hevc --nr-off %*
echo.
pause
