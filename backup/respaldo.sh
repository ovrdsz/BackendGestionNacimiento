#!/bin/sh
set -eu

# Copia diaria de PostgreSQL y de los archivos de /media.
# shortcut: base y media se copian por separado; con actividad simultánea pueden
# quedar desfasados. Migrar a snapshots de volumen si se exige consistencia estricta.
RETENCION_DIAS="${RESPALDO_RETENCION_DIAS:-7}"
DESTINO="${RESPALDO_DIR:-/respaldos}"
FECHA="$(date +%Y-%m-%d_%H%M%S)"
umask 077

mkdir -p "$DESTINO"
echo "[respaldo] Inicio $FECHA"

pg_dump \
  --host="${POSTGRES_HOST:-db}" \
  --port="${POSTGRES_PORT:-5432}" \
  --username="$POSTGRES_USER" \
  --dbname="$POSTGRES_DB" \
  --format=custom \
  --file="$DESTINO/base-$FECHA.dump.tmp"
mv "$DESTINO/base-$FECHA.dump.tmp" "$DESTINO/base-$FECHA.dump"

tar -czf "$DESTINO/media-$FECHA.tar.gz.tmp" -C /media .
mv "$DESTINO/media-$FECHA.tar.gz.tmp" "$DESTINO/media-$FECHA.tar.gz"

# Borra copias más antiguas que la retención configurada.
find "$DESTINO" -maxdepth 1 -type f \
  \( -name 'base-*.dump' -o -name 'media-*.tar.gz' \) \
  -mtime "+$((RETENCION_DIAS - 1))" -delete

echo "[respaldo] Listo: base-$FECHA.dump y media-$FECHA.tar.gz"
