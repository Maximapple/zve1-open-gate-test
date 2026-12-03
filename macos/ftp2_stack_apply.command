#!/bin/bash
# ZV-E1 (firmware 2.02): hardened Wi-Fi-only FTP Transfer settings UI v2 (one USB session: f36/f37 ftpbkclamp first, then o19 ftpinhibit4, g19 ftpbytes, X19 ftpsub, n19/s19 ftp2).
# WRITES into the camera's memory (not firmware, not settings). ftpbkclamp clamps flash Backup writes of FTP Function and Auto FTP Transfer to OFF so even a hard battery pull boots cleanly into stock with zero stuck FTP! icon.
# Before you run: turn Wi-Fi Connect ON in the Network menu (ftpinhibit4 refuses while Wi-Fi is off). Do NOT choose USB LAN / tethering anywhere.
cd "$(dirname "$0")" || exit 1
echo "This applies the hardened Wi-Fi-only FTP Transfer UI (v2, Backup-clamped) in ONE USB session."
echo "Camera: cold booted (battery out 10 s), stills mode, USB connected."
echo "Turn Wi-Fi Connect ON in the Network menu NOW (before running). With Wi-Fi off, ftpinhibit4 refuses."
read -r -p "Type WIFI-ON once Wi-Fi Connect is on: " W
[ "$W" = "WIFI-ON" ] || { echo "Not confirmed: nothing was sent."; exit 1; }
exec "$PWD/run.sh" apply ftp "$@"
