#!/bin/bash
# ZV-E1 (firmware 2.02): put back the 1.7x / 1.8x Anamorphic De-Squeeze Ratios (anamorphic_17_18x_zv_v1: d48). OFFLINE-EMULATED ONLY, NOT YET TESTED ON PHYSICAL HARDWARE.
# 100% volatile RAM-only. A cold boot (battery out for 10 seconds) also returns the camera to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply anamorphic-17-18x-putback "$@"
