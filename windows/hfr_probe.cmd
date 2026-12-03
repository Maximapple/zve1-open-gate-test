@echo off
rem ZV-E1 (firmware 2.02): READ-ONLY probe_17f2728 (h15) for HFR auto-fallback. Zero memory writes.
rem Dumps *(uint16_t*)0x17f2728 and surrounding Imager/core_log words plus checks cpapp-b.bin guards/sites.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hfr-probe %*
echo.
pause
