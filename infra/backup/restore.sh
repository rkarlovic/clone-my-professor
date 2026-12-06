#!/bin/sh
# Restore one backup made by backup.sh: replaces the whole CMP database and the uploaded files
# and LTI key. The setup scripts stop api and worker first and start them again afterwards
# (`setup.ps1 -Restore <name>`, `setup.sh --restore <name>`); nothing may use the database
# while this runs. Before touching anything it checks the backup's checksums and makes a
# backup of the current state ("...-before-restore"), so a restore can itself be undone.
#
# The database is restored into a new database and swapped in only when that worked. Objects
# are owned by the current owner role (--no-owner), so a backup restores into a fresh
# installation with new passwords too. The secrets in .env are not part of a backup.
# Needs CMP_APP_DB_USER (the application role gets CONNECT on the restored database).
set -eu

BACKUP_DIR=${BACKUP_DIR:-/backups}
DATA_DIR=${DATA_DIR:-/data}
name=${1:-}
if [ -z "$name" ] || [ ! -d "$BACKUP_DIR/$name" ]; then
    [ -n "$name" ] && echo "restore: no backup named '$name'."
    echo "restore: backups available (newest first):"
    ls -1d "$BACKUP_DIR"/cmp-* 2>/dev/null | sort -r | xargs -r -n1 basename | sed 's/^/  /'
    exit 2
fi
src="$BACKUP_DIR/$name"

echo "restore $name: checking the backup..."
(cd "$src" && sha256sum -c --quiet SHA256SUMS)
pg_restore --list "$src/database.dump" > /dev/null

echo "restore $name: first a backup of the current state..."
BACKUP_LABEL=before-restore BACKUP_KEEP_DAYS=100000 sh "$(dirname "$0")/backup.sh"

echo "restore $name: database..."
# Into a new database first, then swap the names: if the restore fails the old database is
# untouched, and tables that a newer schema added never survive next to the restored ones.
db=$PGDATABASE
new="${db}_restore"
q() { psql -X -v ON_ERROR_STOP=1 -d postgres -qAt "$@"; }
q -c "DROP DATABASE IF EXISTS \"$new\""
q -c "CREATE DATABASE \"$new\" OWNER \"$PGUSER\""
if ! pg_restore --no-owner --exit-on-error --dbname="$new" "$src/database.dump"; then
    q -c "DROP DATABASE IF EXISTS \"$new\""
    echo "restore $name: FAILED, the database was not changed."
    exit 1
fi
q -c "GRANT CONNECT ON DATABASE \"$new\" TO \"${CMP_APP_DB_USER:?}\""
q -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$db' AND pid <> pg_backend_pid()" > /dev/null
q <<SQL
BEGIN;
ALTER DATABASE "$db" RENAME TO "${db}_before_restore";
ALTER DATABASE "$new" RENAME TO "$db";
COMMIT;
SQL
q -c "DROP DATABASE \"${db}_before_restore\""

if [ -f "$src/files.tar.gz" ]; then
    echo "restore $name: files..."
    for p in uploads keys; do
        rm -rf "${DATA_DIR:?}/$p"
    done
    tar --extract --gzip --numeric-owner --same-permissions --file="$src/files.tar.gz" -C "$DATA_DIR"
fi
echo "restore $name: done."
