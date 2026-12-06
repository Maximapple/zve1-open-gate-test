#!/bin/bash
# ZV-E1 (firmware 2.02, offline-emulated only): put the Video NR native menu and Custom Key (nrmenu_apply) back to stock in RAM. A cold boot (battery out for 10 seconds) returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply nrmenu-putback "$@"
