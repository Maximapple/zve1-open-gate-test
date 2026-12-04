#!/bin/bash
# ZV-E1 (firmware 2.02): restore stock non-InfoLITHIUM battery % suppression and caution checks (appFw.so).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply battpct-putback "$@"
