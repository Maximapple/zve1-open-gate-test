@echo off
rem ZV-E1 (firmware 2.02): put back the hardened Wi-Fi-only FTP Transfer settings UI v2 in reverse order (s20, n20, X20, g20, o20, f38 last).
rem Set FTP Function to Off in the menu first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" ftp-putback %*
echo.
pause
