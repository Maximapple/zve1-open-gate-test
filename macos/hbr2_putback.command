#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
VERSION="1.2"
export KIT_LAUNCHER="ZV-E1 hbr2 putback" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 hbr2 putback - kit $VERSION"
echo "==== ZV-E1 hbr2 putback, kit $VERSION ===="
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hbr2-putback "$@"
