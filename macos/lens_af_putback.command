#!/bin/bash
# ZV-E1 (firmware 2.02): put 3rd-Party Lens AF Compatibility Filter Bypass (lens_af_apply) back to stock. WRITES into the camera's volatile memory (not firmware, not settings).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply lens-af-putback "$@"
