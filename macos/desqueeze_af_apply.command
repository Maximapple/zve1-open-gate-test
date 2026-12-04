#!/bin/bash
# ZV-E1 (firmware 2.02): De-Squeeze AF & Tracking Box Fix + HDMI r0==2 rect gate (desqueeze_af_zv_v1: d43 check, d44 apply).
# OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM writes; BKID 0x02cf1744 is never written).
# A cold boot (battery out for 10 seconds) returns the camera to stock. Put back with desqueeze_af_putback.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply desqueeze-af "$@"
