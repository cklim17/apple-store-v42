#!/usr/bin/env bash
set -euo pipefail
umask 077
destination=${1:?Укажите каталог для резервной копии}
ctl=(docker compose exec -T)
mkdir -p "$destination"
stage=$(mktemp -d "$destination/.forma-backup-XXXXXXXX")
trap 'rm -f "$stage/"*.dump "$stage/rabbitmq.json"; rmdir "$stage"' EXIT

for service in identity commerce payments delivery; do
  "${ctl[@]}" "pg-$service" sh -ec '
    PGPASSWORD="$POSTGRES_PASSWORD" pg_dump --username=postgres --dbname="$POSTGRES_DB" --format=custom
  ' > "$stage/$service.dump"
  "${ctl[@]}" "pg-$service" pg_restore --list < "$stage/$service.dump" > /dev/null
done
"${ctl[@]}" broker sh -ec '
  path=$(mktemp)
  trap "rm -f \"$path\"" EXIT
  rabbitmqctl --quiet export_definitions "$path" >&2
  cat "$path"
' > "$stage/rabbitmq.json"
python3 -m json.tool "$stage/rabbitmq.json" > /dev/null

ready="$destination/forma-$(date -u +%Y%m%dT%H%M%SZ)-${stage##*-}"
mv "$stage" "$ready"
trap - EXIT
printf '%s\n' "$ready"
