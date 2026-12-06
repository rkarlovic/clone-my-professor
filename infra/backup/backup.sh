#!/bin/sh
# One backup of a CMP installation: the database (pg_dump, custom format) and the files that
# cannot be re-created (uploaded course files, the LTI tool key). Not included, on purpose:
# the parse cache and model downloads (re-created on demand) and the secrets in .env (keep a
# copy of .env somewhere safe yourself; a restore on a new machine needs the same token values).
#
# Runs in the `backup` service (infra/docker-compose.yml) as root, so it can read the LTI key;
# the result is handed to BACKUP_OWNER (uid:gid) when set. Writes to a temporary folder first
# and renames it at the end, so a half-finished backup never looks like a finished one.
#
# Env: PGHOST, PGUSER, PGPASSWORD, PGDATABASE; BACKUP_DIR (/backups), DATA_DIR (/data),
#      BACKUP_KEEP_DAYS (14; the newest 3 are always kept), BACKUP_OWNER, BACKUP_LABEL.
# Backups hold student questions (rule 9): they stay inside the installation.
set -eu

BACKUP_DIR=${BACKUP_DIR:-/backups}
DATA_DIR=${DATA_DIR:-/data}
KEEP_DAYS=${BACKUP_KEEP_DAYS:-14}
name="cmp-$(date +%Y%m%d-%H%M%S)${BACKUP_LABEL:+-$BACKUP_LABEL}"
tmp="$BACKUP_DIR/.$name.partial"
mkdir -p "$BACKUP_DIR"
rm -rf "$BACKUP_DIR"/.*.partial
mkdir "$tmp"

echo "backup $name: database..."
pg_dump --format=custom --compress=6 --file="$tmp/database.dump"

echo "backup $name: files..."
parts=""
for p in uploads keys; do
    [ -e "$DATA_DIR/$p" ] && parts="$parts $p"
done
if [ -n "$parts" ]; then
    # shellcheck disable=SC2086  # one word per folder
    tar --create --gzip --numeric-owner --file="$tmp/files.tar.gz" -C "$DATA_DIR" $parts
fi

{
    echo "name=$name"
    echo "created=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "database=$PGDATABASE"
    echo "server=$(psql -XAtc 'show server_version')"
    echo "schema=$(psql -XAtc 'select version_num from alembic_version' 2>/dev/null || echo unknown)"
    echo "files=${parts# }"
} > "$tmp/backup.info"
(cd "$tmp" && sha256sum database.dump $( [ -f files.tar.gz ] && echo files.tar.gz ) > SHA256SUMS)

mv "$tmp" "$BACKUP_DIR/$name"
[ -n "${BACKUP_OWNER:-}" ] && chown -R "$BACKUP_OWNER" "$BACKUP_DIR/$name"
echo "backup $name: done, $(du -sh "$BACKUP_DIR/$name" | cut -f1)"

# Prune: older than KEEP_DAYS, but never one of the newest three.
ls -1d "$BACKUP_DIR"/cmp-* 2>/dev/null | sort -r | tail -n +4 | while read -r old; do
    if [ -n "$(find "$old" -maxdepth 0 -mtime +"$KEEP_DAYS")" ]; then
        echo "backup: removing $(basename "$old") (older than $KEEP_DAYS days)"
        rm -rf "$old"
    fi
done
