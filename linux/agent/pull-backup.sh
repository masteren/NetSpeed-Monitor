#!/bin/bash
# Pull the newest server database backup over SSH and keep KEEP_DAYS days.
# The server side is send-latest-backup.sh as a forced command, so this key
# can fetch one file and do nothing else.
#
#   HOST       e.g. ubuntu@100.x.y.z (required)
#   KEY        SSH key (default: ~/.ssh/netspeed_backup)
#   DEST       where copies go (default: ~/backup/netspeed)
#   KEEP_DAYS  default 30
set -euo pipefail
umask 077
HOST=${HOST:?set HOST, e.g. ubuntu@100.x.y.z}
KEY=${KEY:-$HOME/.ssh/netspeed_backup}
DEST=${DEST:-$HOME/backup/netspeed}
KEEP_DAYS=${KEEP_DAYS:-30}

mkdir -p "$DEST"
tmp=$(mktemp "$DEST/.pull.XXXXXX")
trap 'rm -f "$tmp"' EXIT
LC_ALL=C LANG=C ssh -T -i "$KEY" -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=30 "$HOST" > "$tmp"
# Only a copy that SQLite reads as intact may replace an earlier one.
python3 - "$tmp" <<'PY'
import sqlite3, sys
db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
result = db.execute("PRAGMA integrity_check").fetchone()[0]
rows = db.execute("SELECT COUNT(*) FROM minutes").fetchone()[0]
if result != "ok":
    sys.exit("integrity check failed: " + result)
print(f"{rows} minutes of data", end=" ")
PY
out="$DEST/netspeed-$(date +%F).db"
mv "$tmp" "$out"
trap - EXIT
find "$DEST" -name 'netspeed-*.db' -mtime +"$KEEP_DAYS" -delete
echo "$(date '+%F %T') ok $out $(du -h "$out" | cut -f1)"
