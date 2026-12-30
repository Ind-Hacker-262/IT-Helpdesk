# QR Code-Based IT Ticketing & Helpdesk Management System

Production-grade Django 5 IT asset, QR code, and multi-complaint ticketing system built for hospitals and educational institutions.

## Core Capabilities
- **Role-Based Access Control**: Super Admin, Admin, Technician, and passwordless Staff submission/tracking via unguessable `tracking_token`.
- **Department & Asset Management**: Dynamic departments, device inventory, automatic QR generation (`qrcode` + `Pillow`), printable sticker sheets (HTML & ReportLab PDF), bulk ZIP export, and authorized QR regeneration with revocation.
- **Inactive Device Fallback**: Scanning an inactive or retired device blocks device-linked tickets and displays a general complaint form bound to that device's department.
- **Multi-Complaint Tickets**: Single sequential ticket (`TKT-YYYY-NNNNNN`, concurrency-safe) grouping multiple independent `ComplaintItem`s with per-item technician assignment, status history, work notes, and staff resolution confirmation/reopen.
- **SLA & Escalations**: Configurable business-calendar SLA engine excluding weekends and holidays, `On Hold` clock pausing, SLA extensions with mandatory reasons, Celery Beat monitoring, and automatic/manual escalations.
- **Dashboards & Reports**: Role-specific dashboards with Chart.js analytics from PostgreSQL plus filtered Excel (`.xlsx`) and PDF exports.

## Local Development Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux:   source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_defaults
python manage.py createsuperuser
python manage.py runserver
```

## Running Tests

```bash
pytest
```

## Ubuntu Server 24.04 Production Deployment

1. **System packages**:
   ```bash
   sudo apt update
   sudo apt install -y python3.12 python3.12-venv postgresql postgresql-contrib redis-server nginx certbot python3-certbot-nginx
   ```
2. **Database & Redis**:
   - Create PostgreSQL database `it_helpdesk` and user `helpdesk_user`.
   - Ensure `redis-server` is enabled and running.
3. **Application setup** (in `/opt/it_helpdesk`):
   ```bash
   python3.12 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cp .env.example .env  # set DJANGO_SETTINGS_MODULE=config.settings.prod, real SECRET_KEY, DATABASE_URL, REDIS_URL
   .venv/bin/python manage.py migrate
   .venv/bin/python manage.py seed_defaults
   .venv/bin/python manage.py collectstatic --noinput
   ```
4. **Systemd & Nginx**:
   - Copy `deploy/systemd/*.service` to `/etc/systemd/system/` and enable `helpdesk-gunicorn`, `helpdesk-celery`, and `helpdesk-celerybeat`.
   - Copy `deploy/nginx/helpdesk.conf` to `/etc/nginx/sites-available/helpdesk` and enable it; obtain TLS certificates via `certbot --nginx`.
5. **Backups**:
   - Schedule `deploy/scripts/backup_db.sh` via cron for daily `pg_dump` and media archive backups.

## Vercel Deployment (Serverless + Managed PostgreSQL)

1. Push this repository to GitHub/GitLab/Bitbucket and import it into Vercel.
2. Provision a managed PostgreSQL database (Neon, Supabase, or Vercel Postgres).
3. Configure Vercel Environment Variables:
   - `DJANGO_SETTINGS_MODULE=config.settings.vercel`
   - `DJANGO_SECRET_KEY=<long-random-secret>`
   - `DATABASE_URL=<postgres-connection-string>`
   - `CREATE_DEFAULT_ADMIN=True` (creates initial `admin` / `admin` Super Admin on first build; remove or change password after signing in)
   - `CRON_SECRET=<random-secret>` (used by Vercel Cron for `/sla/cron/evaluate/`)
4. Deploy. `vercel.json` builds static files via `deploy/vercel/build.sh`, runs migrations and `seed_defaults`, and routes traffic through `api/index.py`.
5. Sign in at `/login/` with `admin` / `admin`, register a workstation under **Devices & QR**, print its QR sticker, and test scanning `/report/<ASSET_ID>/?t=<token>`.

