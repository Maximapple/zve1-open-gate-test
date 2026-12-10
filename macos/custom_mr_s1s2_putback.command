#!/bin/bash
# ZV-E1 (firmware 2.02): put back Custom MR during S1/S2 Half-Press (custom_mr_s1s2_zv_v1, contrib/zv-e1/custom_mr_s1s2). OFFLINE-EMULATED ONLY.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply custom-mr-s1s2-putback "$@"
