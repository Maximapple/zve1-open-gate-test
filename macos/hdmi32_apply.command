#!/bin/bash
# ZV-E1 (firmware 2.02): Clean 3:2 pillarboxed HDMI (1620x1080 / 3240x2160) & uncropped 3:2 anamorphic HDMI de-squeeze (m43 check, m44 apply).
# Status: offline-emulated only, not yet tested on physical hardware.
# WRITES into the camera's volatile RAM only (zero flash writes; battery out for 10 seconds returns stock). Put back with hdmi32_putback.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32 "$@"
