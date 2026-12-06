#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# The desktop window of this kit: the launchers' applies with buttons and boxes (desktop/README.md). Run setup.sh first.
# Needs tkinter: Debian/Ubuntu python3-tk, Fedora python3-tkinter, Arch tk.
VERSION="1.0"
export KIT_LAUNCHER="ZV-E1 open gate window" KIT_VERSION="$VERSION"
echo "==== ZV-E1 open gate window, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
PY="$PWD/.venv/bin/python"
close() { echo; echo "(ZV-E1 open gate window, kit $VERSION, finished)"; read -r -p "Press Return to close. "; exit "$1"; }
# NixOS and Nix, as run.sh: inside this folder's nix shell (libusb's library path); IN_NIX_SHELL stops a second entry.
if [ -z "$IN_NIX_SHELL" ] && [ -e /nix/store ] && command -v nix-shell >/dev/null 2>&1 && [ -e "$PWD/shell.nix" ]; then
  exec nix-shell "$PWD/shell.nix" --run "$(printf '%q ' "$PWD/$(basename "$0")" "$@")"
fi
if [ ! -x "$PY" ]; then
  echo "Python environment missing: run setup.sh first."
  close 1
fi
if ! "$PY" -I -c 'import tkinter' 2>/dev/null; then
  echo "This Python has no tkinter: install it with your distribution's package manager (Debian/Ubuntu: python3-tk,"
  echo "Fedora: python3-tkinter, Arch: tk), then run this again."
  close 1
fi
"$PY" -I -B "$PWD/../desktop/open_gate_window.py"
echo "(ZV-E1 open gate window, kit $VERSION, finished)"
