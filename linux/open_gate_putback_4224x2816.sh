#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# ZV-E1 (firmware 2.02): put the 4224x2816 state back to stock (press C2 until the screen is at 3:2 first). After the 300 Mbps apply use open_gate_putback_4224x2816_300mbps.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="1.0"
export KIT_LAUNCHER="ZV-E1 open gate putback 4224x2816" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 open gate putback 4224x2816 - kit $VERSION"
echo "==== ZV-E1 open gate putback 4224x2816, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply putback4224 "$@"
