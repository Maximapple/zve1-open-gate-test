#!/bin/bash
# Sony ZV-E1 (firmware 2.02): read-only check for Aspect Markers 16:9 unlock (AS36) and Backup_write@PLT+8 clamp (AB36).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
echo "==== ZV-E1 Aspect Markers Check (read-only) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers-check "$@"
