#!/bin/bash
# ZV-E1 (firmware 2.02): restore the stock Focus Magnifier Bright Monitoring exclusion in appFw.so.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply brightmag-putback "$@"
