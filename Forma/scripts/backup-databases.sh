#!/bin/sh
set -eu
umask 077
stamp=$(date -u +%Y%m%dT%H%M%SZ)
for service in identity commerce payments delivery; do
    mkdir -p "/backups/$service"
    target="/backups/$service/$stamp.dump"
    PGPASSWORD=$(cat "/run/secrets/$service-owner") pg_dump -h "pg-$service" -U postgres -Fc -f "$target.part" "$service"
    pg_restore -l "$target.part" >/dev/null
    mv "$target.part" "$target"
    find "/backups/$service" -name '*.dump' -mtime +6 -delete
done
