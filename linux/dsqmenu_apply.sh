#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# ZV-E1 (firmware 2.02): the menu item "De-Squeeze Display" in Display Option (stills and movie) with nine ratio choices, usable on a custom key. WRITES into the camera's memory (not firmware, not settings).
# A cold boot (battery out for 10 seconds) returns it to stock (a custom key then stays assigned but does nothing until you apply again). Put back with dsqmenu_putback.
# Apply an open-gate state first (its screen step S16 is what the movie lines need; without it only the stills lines work). Sony's own De-Squeeze setting is never touched.
# The step has its own read-only check (d36) and writes nothing unless every guard and site is as in the file.
VERSION="1.0"
export KIT_LAUNCHER="ZV-E1 dsqmenu apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "ZV-E1 dsqmenu apply - kit $VERSION"
echo "==== ZV-E1 dsqmenu apply, kit $VERSION ===="
echo "ZV-E1 open gate test kit $VERSION (build 622b76863cb7ffaa679c7a23b4708a9c) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dsqmenu "$@"
