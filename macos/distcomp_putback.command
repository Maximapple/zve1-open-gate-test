#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
VERSION="1.2"
export KIT_LAUNCHER="ZV-E1 distcomp putback" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 distcomp putback - kit $VERSION"
echo "==== ZV-E1 distcomp putback, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply distcomp-putback "$@"
