#!/bin/bash
# ZV-E1 (firmware 2.02): HDMI Cinema OSD 3:2 (HDMI Info. Display = On + Cinema OSD rect preservation; m46 check, m47 apply).
# Status: offline-emulated only, not yet tested on physical hardware.
# WRITES into the camera's volatile RAM only (zero flash writes; battery out for 10 seconds returns stock). Put back with hdmi32_pro_putback.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-pro "$@"
