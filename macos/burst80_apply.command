#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# ZV-E1 (firmware 2.02), stills: RAW continuous shooting at 80 ms instead of 100 ms for the Hi+ speed (the contributed design in contrib/zv-e1/burst). One PAL ZV-E1 measured 12.49 fps over 42 RAW shots.
# WRITES into the camera's memory (a 3-word table in the coprocessor RAM; not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock. Put back with burst80_putback.
# Independent of the open-gate states. Long bursts, heat, AF and image quality were not tested. Cold boot with the battery out before running, stills mode.
VERSION="1.0"
export KIT_LAUNCHER="ZV-E1 burst80 apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 burst80 apply - kit $VERSION"
echo "==== ZV-E1 burst80 apply, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply burst80 "$@"
