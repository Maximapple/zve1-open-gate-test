#!/bin/bash
# ZV-E1 (firmware 2.02): put back Shutter Angle (shutterangle3_zv_v1, u38). Restores 14 hooks first, then the cave.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply shutterangle3-putback "$@"
