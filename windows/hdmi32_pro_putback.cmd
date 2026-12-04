@echo off
rem ZV-E1 (firmware 2.02): put HDMI Cinema OSD 3:2 (hdmi32_pro_apply, m48) back to stock.
rem Status: offline-emulated only, not yet tested on physical hardware.
rem WRITES into the camera's volatile RAM only (zero flash writes; battery out for 10 seconds returns stock).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hdmi32-pro-putback %*
echo.
pause
