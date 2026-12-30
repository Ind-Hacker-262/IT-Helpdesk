#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 2 ]; then
    echo "Usage: $0 <db_dump_file> <media_tar_gz>"
    exit 1
fi

DB_DUMP="$1"
MEDIA_TAR="$2"
DB_NAME="${DB_NAME:-it_helpdesk}"
DB_USER="${DB_USER:-helpdesk_user}"
MEDIA_DIR="/opt/it_helpdesk/media"

pg_restore -U "${DB_USER}" -d "${DB_NAME}" --clean --if-exists "${DB_DUMP}"
mkdir -p "${MEDIA_DIR}"
tar -xzf "${MEDIA_TAR}" -C "${MEDIA_DIR}"
echo "Restore completed."
