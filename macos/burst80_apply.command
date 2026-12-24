#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 leogenot, Maximapple (contributors; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit the authors above, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
VERSION="1.1"
export KIT_LAUNCHER="ZV-E1 burst80 apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 burst80 apply - kit $VERSION"
echo "==== ZV-E1 burst80 apply, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 2d11fb31ad8aa0c5ce15a96b600b2fc1) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
# ZV-E1 (firmware 2.02), stills: RAW continuous shooting at 80 ms instead of 100 ms for the Hi+ speed (the contributed design in contrib/zv-e1/burst). One PAL ZV-E1 measured 12.49 fps over 42 RAW shots with the step of kits before 1.1; this kit's step (W16) has the same effect and is emulated only.
# WRITES into the camera's memory (six pointers in the coprocessor RAM; not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock. Put back with burst80_putback.
# If this camera ever ran this step from a kit before 1.1, run burst80_putback once: that step wrote into a table that the camera saves.
# Independent of the open-gate states. Long bursts, heat, AF and image quality were not tested. Cold boot with the battery out before running, stills mode.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply burst80 "$@"
