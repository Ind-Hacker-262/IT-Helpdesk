# Known Issues & Pending Features

## Environment Verification Note
- Local test execution ran on Windows 11 with Python 3.13 using the SQLite/LocMemCache fallback in `config/settings/dev.py` because PostgreSQL and Redis services are not installed on this local host.
- Production (`config/settings/prod.py`) strictly enforces PostgreSQL (`DATABASE_URL`), Redis (`REDIS_URL`, `CELERY_BROKER_URL`), and HTTPS security headers. Verify migrations and concurrent ticket numbering against PostgreSQL on the target Ubuntu 24.04 server before go-live.
