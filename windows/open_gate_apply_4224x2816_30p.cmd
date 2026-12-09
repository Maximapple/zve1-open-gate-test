@echo off
rem ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
rem Apply 4224x2816 open gate at 24p and 30p (29.97p) (L13, N16, W5, K16, W19; pass --rate300 for 300 Mbps or --no-meta).
rem Camera playback is unsupported at 4224x2816 ("nicht darstellbar"); inspect recorded clips on a computer. Do NOT record 50p/60p/120p or HD.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" apply4224-30 %*
echo.
pause
