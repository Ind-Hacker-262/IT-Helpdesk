#!/usr/bin/env bash
set -euo pipefail

export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.vercel}"

# Use an isolated build venv to avoid PEP 668 externally-managed-environment errors
python3 -m venv /tmp/build_venv
/tmp/build_venv/bin/pip install --upgrade pip
/tmp/build_venv/bin/pip install -r requirements.txt

/tmp/build_venv/bin/python manage.py collectstatic --noinput

if [ -n "${DATABASE_URL:-}" ]; then
    /tmp/build_venv/bin/python manage.py migrate --noinput
    /tmp/build_venv/bin/python manage.py seed_defaults
fi
