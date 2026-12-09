#!/bin/bash
# ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Apply 4224x2816 open gate at 24p and 30p (29.97p) (L13, N16, W5, K16, W19; pass --rate300 for 300 Mbps or --no-meta).
# Camera playback is unsupported at 4224x2816 ("nicht darstellbar"); inspect recorded clips on a computer.
# Do NOT record at 50p/60p/120p or HD. Put back with open_gate_putback_4224x2816_30p.command (matching flags).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply apply4224-30 "$@"
