#!/bin/bash
# ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Put back the 30p (29.97p) 3840x2560 open-gate state (O20, L17, O6, L14). Press C2 until the screen is at 3:2 first.
# Pass the same flags used on apply (e.g. --si, --no-meta). Cold boot (battery out for 10 seconds) also restores stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply putback30 "$@"
