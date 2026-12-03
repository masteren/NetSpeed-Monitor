#!/bin/bash
# Forced command for the off-site backup key: writes the newest database
# backup to stdout and nothing else. Refuses a stale backup, so a broken
# cron job on this server shows up as a failed pull instead of old data.
#
# In ~/.ssh/authorized_keys (one line):
#   restrict,from="<puller's IP>",command="/home/ubuntu/apps/netspeed/send-latest-backup.sh" ssh-ed25519 AAAA... netspeed-backup
set -euo pipefail
DIR=${DIR:-$HOME/backup/netspeed}
MAX_AGE_HOURS=${MAX_AGE_HOURS:-36}
newest=$(ls -1t "$DIR"/netspeed-*.db 2>/dev/null | head -n 1 || true)
if [ -z "$newest" ]; then
    echo "no backup found in $DIR" >&2; exit 1
fi
age=$(( ($(date +%s) - $(stat -c %Y "$newest")) / 3600 ))
if [ "$age" -gt "$MAX_AGE_HOURS" ]; then
    echo "newest backup $newest is ${age} h old" >&2; exit 1
fi
cat "$newest"
