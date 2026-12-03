@echo off
rem ZV-E1 (firmware 2.02): HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_zv_v2). OFFLINE-EMULATED ONLY (NOT YET RUN ON A CAMERA).
rem Run hfr_probe.cmd first to verify live 0x17f2728. WRITES into camera memory (not firmware, not settings).
rem Replaces L16/S16/xml3x2/hdmi32v2. Put back with hfr_fallback_putback.cmd or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hfr-fallback %*
echo.
pause
