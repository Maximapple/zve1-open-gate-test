@echo off
rem ZV-E1 (firmware 2.02): show Camera ID, Reel Number, Camera Position and the "Cam ID + Reel#" File Name Format choice in the menus (contrib/zv-e1/camid). Menus checked on one PAL ZV-E1; what a clip is then named was not tested.
rem WRITES into the camera's memory (menu words, one support byte; not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock. Put back with camid_putback.
rem Before camid_putback or switching off: set File Name Format back to Standard. Independent of the open-gate states. Cold boot with the battery out before running, stills mode.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\zv_apply.py" camid %*
echo.
pause
