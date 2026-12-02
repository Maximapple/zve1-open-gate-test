@echo off
rem ZV-E1 (firmware 2.02): Shutter Angle (shutterangle3_zv_v1, u36/u37). WRITES into the camera's memory (not firmware, not settings).
rem Press top C1 in Movie mode (M / S / Flex-Exp Manual-Tv) to toggle Shutter Angle ON/OFF with centered 180-deg display and automatic FPS sync.
rem Put back with shutterangle3_putback or a 10-second battery pull.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" shutterangle3 %*
echo.
pause
