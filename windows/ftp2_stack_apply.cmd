@echo off
rem ZV-E1 (firmware 2.02): hardened Wi-Fi-only FTP Transfer settings UI v2 (one USB session: f36/f37 ftpbkclamp first, then o19 ftpinhibit4, g19 ftpbytes, X19 ftpsub, n19/s19 ftp2).
rem WRITES into the camera's memory (not firmware, not settings). Turn Wi-Fi Connect ON in Network first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
set /p W=Type WIFI-ON once Wi-Fi Connect is ON in the Network menu: 
if /i not "%W%"=="WIFI-ON" (
  echo Not confirmed: nothing was sent.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" ftp %*
echo.
pause
