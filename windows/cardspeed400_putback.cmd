@echo off
rem ZV-E1 (firmware 2.02): put the tiered <= 400 Mbps card-speed cap (cardspeed400_apply) back to stock. WRITES into volatile RAM only.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" cardspeed400-putback %*
echo.
pause
