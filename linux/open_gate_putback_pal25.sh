#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# ZV-E1 (firmware 2.02) set to PAL: put the PAL default state (open_gate_apply_pal25) back to stock, the file header height included (press C2 until the screen is at 3:2 first; stills mode).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="1.0"
export KIT_LAUNCHER="ZV-E1 open gate putback pal25" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 open gate putback pal25 - kit $VERSION"
echo "==== ZV-E1 open gate putback pal25, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply putbackpal25 "$@"
