# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Sony ZV-E1 open gate: the Nix/NixOS shell for the linux launchers.
#
# python3 and libusb as nixpkgs provides them, with the library path exported: NixOS has no
# ldconfig cache, so Python's ctypes (and pyusb through it) cannot find libusb without the
# path, and nothing of the kit can talk USB. Enter it by hand with:
#
#   nix-shell linux/shell.nix
#
# `nix develop linux/` (linux/flake.nix, which wraps this file) brings the same shell with
# nixpkgs pinned by linux/flake.lock instead of this machine's <nixpkgs>.
# linux/setup.sh, run.sh and the launchers put themselves inside this shell when they
# find /nix/store and nix-shell (IN_NIX_SHELL stops a second entry), so nothing needs
# entering by hand on NixOS; on other distributions nothing changes. The pinned Python
# packages stay in the venv that setup.sh builds, as everywhere else.
{ pkgs ? import <nixpkgs> { } }:

pkgs.mkShell {
  name = "zve1-open-gate";
  packages = [ pkgs.python3 pkgs.libusb1 ];
  shellHook = '
    export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [ pkgs.libusb1 ]}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  ';
}
