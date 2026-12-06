#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# The desktop window of this kit: the launchers' applies with buttons and boxes (desktop/README.md). Run setup.command first.
# Needs a Python with Tk 8.6 (python.org's installer has it).
VERSION="1.0"
export KIT_LAUNCHER="ZV-E1 open gate window" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 open gate window - kit $VERSION"
echo "==== ZV-E1 open gate window, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
PY="$PWD/.venv/bin/python"
close() { echo; read -r -p "Press Return to close. "; exit "$1"; }
if [ ! -x "$PY" ]; then
  echo "Python environment missing: run setup.command first."
  close 1
fi
if ! "$PY" -I -c 'import tkinter' 2>/dev/null; then
  echo "This Python has no tkinter. Install Python from python.org, delete macos/.venv and run setup.command again."
  close 1
fi
"$PY" -I -B "$PWD/../desktop/open_gate_window.py"
echo "(ZV-E1 open gate window, kit $VERSION, finished)"
