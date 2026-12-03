#!/bin/bash
# ZV-E1 (firmware 2.02): put back the hardened Wi-Fi-only FTP Transfer settings UI v2 in reverse order (s20, n20, X20, g20, o20, f38 last).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) also returns cleanly to stock.
# As a precaution set FTP Function to Off in the menu first.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply ftp-putback "$@"
