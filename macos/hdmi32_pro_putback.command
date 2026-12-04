#!/bin/bash
# ZV-E1 (firmware 2.02): put HDMI Cinema OSD 3:2 (hdmi32_pro_apply, m48) back to stock.
# Status: offline-emulated only, not yet tested on physical hardware.
# WRITES into the camera's volatile RAM only (zero flash writes; battery out for 10 seconds returns stock).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-pro-putback "$@"
