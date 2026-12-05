@echo off
rem ZV-E1 (firmware 2.02): tiered V30/V60 safe card-speed cap <= 400 Mbps (OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE).
rem Allows <= 400 Mbps profiles on V30/V60 cards while keeping 500M-1200M blocked. WRITES into volatile RAM only; battery pull restores stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" cardspeed400 %*
echo.
pause
