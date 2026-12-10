#!/bin/bash
# ZV-E1 (firmware 2.02): read-only CT6 probe for 16-Ratio Aspect Markers (am36, contrib/zv-e1/ro_probes). OFFLINE-EMULATED ONLY.
# ZERO camera writes (/dev/mem O_RDONLY only); writes only its result file on the camera RAM disk.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers-probe "$@"
