#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 leogenot, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
VERSION="1.1"
export KIT_LAUNCHER="ZV-E1 hevc25 apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 hevc25 apply - kit $VERSION"
echo "==== ZV-E1 hevc25 apply, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 2d11fb31ad8aa0c5ce15a96b600b2fc1) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
# ZV-E1 (firmware 2.02), PAL cameras: XAVC S 4K 25p 100M 4:2:0 8-bit records HEVC 4:2:0 10-bit (the contributed design in contrib/zv-e1/hevc25; it ran on one PAL ZV-E1).
# WRITES into the camera's memory (libmpr.so; not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock. Put back with hevc25_putback.
# On its own this gives a normal 4K HEVC clip; with an open-gate state use that launcher's --hevc option instead (the read-only check at the start of a session refuses a camera that already holds a state).
# Record in the menu entry XAVC S 4K 25p 100M 4:2:0 8-bit only. Cold boot with the battery out before running, stills mode.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hevc25 "$@"
