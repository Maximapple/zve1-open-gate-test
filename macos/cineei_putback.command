#!/bin/bash
# ZV-E1 (firmware 2.02): put back Complete Cine EI suite (bkclamp3 + ceiiso + cineei2: i38, t42, c42). Set Log Shooting = Off first.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply cineei-putback "$@"
