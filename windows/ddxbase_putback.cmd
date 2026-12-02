@echo off
rem ZV-E1 (firmware 2.02): put back the open-gate dead/hot-pixel fix (ddxbase_zv_v1, Issue #30). Restores the commit word first (b17), then zeroes the cave (a17).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" ddxbase-putback %*
echo.
pause
