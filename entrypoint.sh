#!/bin/sh
set -e

# El disco persistente se monta como root; se cede al usuario de la app.
if [ "$(id -u)" = "0" ]; then
  mkdir -p "${MEDIA_ROOT:-/app/media}" "${STATIC_ROOT:-/staticfiles}"
  chown appuser:appuser "${MEDIA_ROOT:-/app/media}" "${STATIC_ROOT:-/staticfiles}"
  exec gosu appuser "$0" "$@"
fi

python manage.py migrate --noinput
python manage.py collectstatic --noinput

exec "$@"
