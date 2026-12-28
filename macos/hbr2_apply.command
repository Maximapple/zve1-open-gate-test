#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
VERSION="1.2"
export KIT_LAUNCHER="ZV-E1 hbr2 apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 hbr2 apply - kit $VERSION"
echo "==== ZV-E1 hbr2 apply, kit $VERSION ===="
echo "OFFLINE-EMULATED ONLY - not yet tested on physical hardware."
echo "Use a V60/V90 SD card for sustained 240-450 Mbps writes."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hbr2 "$@"
