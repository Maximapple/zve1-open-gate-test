#!/bin/bash
# ZV-E1 (firmware 2.02): show Camera ID, Reel Number, Camera Position and the "Cam ID + Reel#" File Name Format choice in the menus (contrib/zv-e1/camid). Menus checked on one PAL ZV-E1; what a clip is then named was not tested.
# WRITES into the camera's memory (menu words, one support byte; not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock. Put back with camid_putback.
# Before camid_putback or switching off: set File Name Format back to Standard. Independent of the open-gate states. Cold boot with the battery out before running, stills mode.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply camid "$@"
