@echo off
rem ZV-E1 (firmware 2.02): HEVC All-Intra XAVC S-I 4K at 3840x2560 (ogfilesih2560_zv_v1, s29). WRITES into the camera's memory (not firmware, not settings).
rem Turns XAVC S-I 4K (23.98p/25p) into HEVC 4:2:2 10-bit All-Intra at 3840x2560 (30 data sites, 0 code sites). Apply on top of 3840x2560 open gate (M19), instead of AVC --si.
rem Put back with sihevc_putback or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" sihevc %*
echo.
pause
