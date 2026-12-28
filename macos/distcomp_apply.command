#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Copyright (C) 2026 Maximapple (contributor; see NOTICE)
# Part of the ZV-E1 open gate test kit, https://github.com/ArcaneLantern/zve1-open-gate-test; terms and credits in NOTICE.
VERSION="1.2"
export KIT_LAUNCHER="ZV-E1 distcomp apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 distcomp apply - kit $VERSION"
echo "==== ZV-E1 distcomp apply, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "OFFLINE-EMULATED ONLY - not yet tested on physical hardware."
# Volatile RAM only: patches 3 Thumb-2 ldrb instructions in cpapp-b.bin (NEVER writes NVRAM 0x019967ef) and unlocks appFw.so menu flags.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply distcomp "$@"
