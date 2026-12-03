#!/bin/bash
# Daily backup of the NetSpeed database and config (keeps the last KEEP_DAYS days).
#
#   APP_DIR    folder with netspeed.db and server.ini (default: this script's folder)
#   DEST       where backups go (default: ~/backup/netspeed)
#   KEEP_DAYS  how many days to keep (default: 14)
#
# Restore: stop the service, copy a netspeed-YYYY-MM-DD.db over netspeed.db
# (delete netspeed.db-wal and -shm), start the service.
set -euo pipefail
umask 077                       # backups hold the agent token and password hash

APP_DIR=${APP_DIR:-$(cd "$(dirname "$0")" && pwd)}
DEST=${DEST:-$HOME/backup/netspeed}
KEEP_DAYS=${KEEP_DAYS:-14}
day=$(date +%F)
out="$DEST/netspeed-$day.db"

mkdir -p "$DEST"
# SQLite's backup API gives a consistent copy while the server keeps writing.
# The copy is checked before it replaces anything, so a bad copy never
# overwrites a good one from earlier today.
python3 - "$APP_DIR/netspeed.db" "$out.tmp" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
src.close()
result = dst.execute("PRAGMA integrity_check").fetchone()[0]
dst.close()
if result != "ok":
    sys.exit("integrity check failed: " + result)
EOF
mv "$out.tmp" "$out"
cp "$APP_DIR/server.ini" "$DEST/server-$day.ini"

find "$DEST" \( -name 'netspeed-*.db' -o -name 'server-*.ini' \) -mtime +"$KEEP_DAYS" -delete
echo "$(date '+%F %T') ok $out $(du -h "$out" | cut -f1)"
