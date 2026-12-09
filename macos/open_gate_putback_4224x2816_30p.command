#!/bin/bash
# ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Put back the 30p (29.97p) 4224x2816 open-gate state (W20, K17, W6, N17, L14). Press C2 until the screen is at 3:2 first.
# Pass matching flags (--rate300, --no-meta) if used on apply. Cold boot (battery out 10s) also restores stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply putback4224-30 "$@"
