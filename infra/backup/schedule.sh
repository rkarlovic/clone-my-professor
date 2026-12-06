#!/bin/sh
# The `backup` service: one backup a day at BACKUP_AT (HH:MM, the TZ of the service; default
# 02:30, before the retention job at 03:17). A failed backup is logged and retried the next
# day; `docker compose logs backup` shows the results.
set -u
at=${BACKUP_AT:-02:30}
echo "backups: every day at $at ($(date +%Z)), into ${BACKUP_DIR:-/backups}, kept ${BACKUP_KEEP_DAYS:-14} days"
while true; do
    now=$(date +%s)
    next=$(date -d "today $at" +%s)
    [ "$next" -le "$now" ] && next=$(date -d "tomorrow $at" +%s)
    sleep $((next - now))
    sh "$(dirname "$0")/backup.sh" || echo "backup FAILED at $(date); next try tomorrow"
done
