# Deploying Wipetrail

Wipetrail is one Docker image plus PostgreSQL. A small virtual machine, a NUC in the workshop or a
Raspberry Pi 4 (the image is built for arm64 too) is plenty for a refurbishing program.

## With Docker Compose

```bash
git clone https://github.com/lobojoel2003/Wipetrail.git && cd Wipetrail
cp .env.example .env
```

Edit `.env`: set `DJANGO_SECRET_KEY` (for example `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`),
`DJANGO_ALLOWED_HOSTS`, your organization's details and `WIPETRAIL_PUBLIC_URL`. Set `POSTGRES_PASSWORD` to
something other than the default. Then:

```bash
mkdir -p keys && docker compose run --rm --no-deps web python manage.py wipetrail_keygen > keys/signing.pem
```

```bash
chmod 600 keys/signing.pem && docker compose up -d
```

```bash
docker compose exec web python manage.py createsuperuser
```

The container applies migrations on start (set `WIPETRAIL_MIGRATE=0` to manage them yourself) and can create
the first administrator from `DJANGO_SUPERUSER_USERNAME` and `DJANGO_SUPERUSER_PASSWORD`.

To pin a release instead of `latest`, set `WIPETRAIL_TAG=1.0.0` in `.env`.

## HTTPS

Run Wipetrail behind a reverse proxy that terminates TLS (Caddy, nginx, Traefik), and set:

```ini
WIPETRAIL_PUBLIC_URL=https://wipetrail.example.org
DJANGO_CSRF_TRUSTED_ORIGINS=https://wipetrail.example.org
WIPETRAIL_BEHIND_PROXY=true
WIPETRAIL_SSL_REDIRECT=true
WIPETRAIL_HSTS_SECONDS=31536000
```

A minimal Caddyfile:

```text
wipetrail.example.org {
  reverse_proxy localhost:8000
}
```

The phone scanner needs HTTPS for camera access (browsers allow the camera only on secure origins). Without
it, the scanner still works with a USB barcode scanner or typed serials.

**Wipe sticks** usually talk to Wipetrail over the workshop LAN by plain HTTP (busybox `wget` on ShredOS may
lack TLS). Keep that LAN private, or give the agent an `https://` URL if your image has TLS support. Station
tokens only allow uploading wipe logs; rotate one from the Stations page if a stick is lost.

## Roles

Put each person in one group in the admin:

- **Technician:** scanning, erasure, testing, handoffs, notes, recycling.
- **Coordinator:** everything a technician can do, plus donors, wipe stations, issuing and revoking
  certificates. Give coordinators *staff status* if they should use `/admin/`.

## Backups

Back up the PostgreSQL database (`pg_dump`) and, separately, the signing key. Certificates, logs and custody
records all live in the database; there is no media directory to back up.

```bash
docker compose exec db pg_dump -U wipetrail wipetrail | gzip > wipetrail-$(date +%F).sql.gz
```

## Integrity checks

Schedule the custody audit; it exits non-zero if any chain was tampered with:

```bash
docker compose exec web python manage.py wipetrail_check_custody
```

## Towns

Towns are added during handoffs ("Use my location" fills in the coordinates), on the Towns page, or in bulk
from a CSV with `name,region,country,latitude,longitude` columns, such as an extract of the U.S. Census
Gazetteer or GeoNames:

```bash
docker compose exec web python manage.py wipetrail_import_towns /path/to/towns.csv
```

## Upgrading

Read the [changelog](../CHANGELOG.md), back up, then:

```bash
docker compose pull && docker compose up -d
```

Within a major version, upgrades need no manual steps; migrations run on start.

## Without Docker

Install Python 3.12+, then `pip install .` (or the wheel from a release), set the same environment variables,
and run:

```bash
python manage.py migrate && python manage.py collectstatic --noinput
```

```bash
gunicorn wipetrail.wsgi:application --bind 0.0.0.0:8000 --workers 3
```
