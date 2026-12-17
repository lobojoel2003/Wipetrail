#!/bin/sh
# Apply migrations (unless WIPETRAIL_MIGRATE=0) and optionally create the first
# administrator from DJANGO_SUPERUSER_USERNAME / _PASSWORD / _EMAIL.
set -e

if [ "${WIPETRAIL_MIGRATE:-1}" = "1" ]; then
    python /app/manage.py migrate --noinput
fi

if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ] && [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
    if python /app/manage.py createsuperuser --noinput \
        --username "$DJANGO_SUPERUSER_USERNAME" --email "${DJANGO_SUPERUSER_EMAIL:-admin@localhost}" 2>/dev/null; then
        echo "Created administrator $DJANGO_SUPERUSER_USERNAME"
    fi
fi

exec "$@"
