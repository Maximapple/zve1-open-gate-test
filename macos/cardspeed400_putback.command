#!/bin/bash
# ZV-E1 (firmware 2.02): put the tiered <= 400 Mbps card-speed cap (cardspeed400_apply) back to stock. WRITES into volatile RAM only. A cold boot (battery out for 10 seconds) returns to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply cardspeed400-putback "$@"
