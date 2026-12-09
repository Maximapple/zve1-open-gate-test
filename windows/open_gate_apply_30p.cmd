@echo off
rem ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
rem Apply 3840x2560 open gate at 24p and 30p (29.97p), including SteadyShot Active modes (0x8c0, 0x28c0, 0x820, 0x2820) (L13, O5, L16, O19).
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
rem Record only at 24p or 30p (29.97p) in XAVC S 4K or XAVC HS 4K (pass --si for XAVC S-I 4K). Do NOT record at 50p/60p/120p.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" apply30 %*
echo.
pause
