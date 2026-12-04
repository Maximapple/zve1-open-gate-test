@echo off
rem ZV-E1 (firmware 2.02): Clean 3:2 pillarboxed HDMI (1620x1080 / 3240x2160) & uncropped 3:2 anamorphic HDMI de-squeeze (m43 check, m44 apply).
rem Status: offline-emulated only, not yet tested on physical hardware.
rem WRITES into the camera's volatile RAM only (zero flash writes; battery out for 10 seconds returns stock). Put back with hdmi32_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" hdmi32 %*
echo.
pause
