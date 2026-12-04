@echo off
rem ZV-E1 (firmware 2.02): HDMI Cinema OSD 3:2 (HDMI Info. Display = On + Cinema OSD rect preservation; m46 check, m47 apply).
rem Status: offline-emulated only, not yet tested on physical hardware.
rem WRITES into the camera's volatile RAM only (zero flash writes; battery out for 10 seconds returns stock). Put back with hdmi32_pro_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hdmi32-pro %*
echo.
pause
