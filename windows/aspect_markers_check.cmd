@echo off
title ZV-E1 Aspect Markers Check
rem Sony ZV-E1 (firmware 2.02): read-only check for Aspect Markers 16:9 unlock (AS36) and Backup_write@PLT+8 clamp (AB36).
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== ZV-E1 Aspect Markers Check (read-only) ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" aspect-markers-check %*
echo.
pause
