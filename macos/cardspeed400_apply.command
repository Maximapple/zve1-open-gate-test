#!/bin/bash
# ZV-E1 (firmware 2.02): tiered V30/V60 safe card-speed cap <= 400 Mbps (OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE).
# Allows <= 400 Mbps profiles on V30/V60 cards while keeping 500M-1200M blocked by the camera's own speed check. WRITES into volatile RAM only.
# A cold boot (battery out for 10 seconds) returns to stock, or run cardspeed400_putback. Independent of open-gate states; refuses if cardspeed (full bypass) is applied.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply cardspeed400 "$@"
