@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=1.0"
title ZV-E1 open gate window - kit %VERSION%
rem The desktop window of this kit: the launchers' applies with buttons and boxes (desktop\README.md). Run setup.cmd first.
cd /d "%~dp0"
echo ==== ZV-E1 open gate window, kit %VERSION% ====
echo ZV-E1 open gate test kit %VERSION% (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\pythonw.exe" (
  echo Python environment missing: run setup.cmd first.
echo (ZV-E1 open gate window, kit %VERSION%, finished)
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -c "import tkinter" 2>nul || (
  echo This Python has no tkinter. Install Python from python.org with "tcl/tk and IDLE" ticked, delete windows\.venv and run setup.cmd again.
echo (ZV-E1 open gate window, kit %VERSION%, finished)
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -I -B "..\desktop\open_gate_window.py"
echo (ZV-E1 open gate window, kit %VERSION%, finished)
