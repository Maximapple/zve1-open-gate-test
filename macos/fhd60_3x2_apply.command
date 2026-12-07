#!/bin/bash
# ZV-E1 (firmware 2.02): apply 1920x1280 50p/59.94p 3:2 Open Gate (fhd60_3x2_zv_v1, contrib/zv-e1/fhd60_3x2). OFFLINE-EMULATED ONLY.
# WRITES into the camera's volatile RAM only (cpapp cave @ 0xc44500, libmpr cave @ 0x675e0, av-cam, 0 B BK4/Backup writes). A cold boot (battery out for 10 seconds) returns it to stock. Put back with fhd60_3x2_putback.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply fhd60-3x2 "$@"
