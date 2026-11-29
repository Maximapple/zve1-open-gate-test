@echo off
rem ZV-E1 (firmware 2.02): the camera no longer refuses a memory card for being too slow for a movie setting (libmpr.so RateCheck::GetMediaTransferRateInh: two stores become NOPs). WRITES into the camera's memory (not firmware, not settings).
rem A cold boot (battery out for 10 seconds) returns it to stock. Put back with cardspeed_putback. Independent of the open-gate states. The step has its own read-only check (f18) and writes nothing unless libmpr.so is as in the 2.02 file.
rem If a card cannot keep up with the setting, the recording stops and the clip can be lost: use a card with nothing you need.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" cardspeed %*
echo.
pause
