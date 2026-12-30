#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${1:-/var/backups/it_helpdesk}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
DB_NAME="${DB_NAME:-it_helpdesk}"
DB_USER="${DB_USER:-helpdesk_user}"
MEDIA_DIR="/opt/it_helpdesk/media"

mkdir -p "${BACKUP_DIR}"
pg_dump -U "${DB_USER}" -F c -f "${BACKUP_DIR}/db_${TIMESTAMP}.dump" "${DB_NAME}"
tar -czf "${BACKUP_DIR}/media_${TIMESTAMP}.tar.gz" -C "${MEDIA_DIR}" .
find "${BACKUP_DIR}" -type f -mtime +30 -delete
echo "Backup completed: ${BACKUP_DIR}/db_${TIMESTAMP}.dump"
