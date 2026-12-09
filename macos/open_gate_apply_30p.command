#!/bin/bash
# ZV-E1 (firmware 2.02), 59.94 Hz (NTSC): OFFLINE-EMULATED ONLY — NOT YET TESTED ON A PHYSICAL ZV-E1.
# Apply 3840x2560 open gate at 24p and 30p (29.97p), including SteadyShot Active modes (0x8c0, 0x28c0, 0x820, 0x2820),
# file headers 3840x2560, the screen at 3:2, and the raw write buffer (L13, O5, L16, O19).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
# Record only at 24p or 30p (29.97p) in XAVC S 4K or XAVC HS 4K (pass --si to include XAVC S-I 4K at 24p/30p, offline-emulated only).
# Do NOT record at 50p/60p/120p. Put back with open_gate_putback_30p.command (use matching flags such as --si).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply apply30 "$@"
