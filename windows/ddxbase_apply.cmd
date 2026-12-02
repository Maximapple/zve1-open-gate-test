@echo off
rem ZV-E1 (firmware 2.02): open-gate dead/hot-pixel fix (ddxbase_zv_v1, Issue #30). WRITES into the camera's memory (not firmware, not settings).
rem Redirects open-gate 0x8c0/0x28c0/0x820/0x2820 defect-pixel lookup to Sony's full-sensor 0x8000 BASE list; stock modes pass through untouched.
rem Has its own read-only check (b15) first, then atomic cave (a16) and single commit word (b16). Put back with ddxbase_putback or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" ddxbase %*
echo.
pause
