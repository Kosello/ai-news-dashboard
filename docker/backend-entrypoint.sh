#!/bin/sh
set -eu

mkdir -p /data/media /data/static

python manage.py migrate --noinput
python manage.py collectstatic --noinput

exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-2}" \
    --timeout "${GUNICORN_TIMEOUT:-360}" \
    --access-logfile - \
    --error-logfile -
