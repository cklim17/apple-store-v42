#!/usr/bin/env bash
set -euo pipefail
source_dir=${1:?Укажите каталог с экспортом}
container=$(docker run -d --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine -c listen_addresses=)
trap 'docker rm -fv "$container" >/dev/null' EXIT
for ((i=0; i<60; i++)); do
    if docker exec "$container" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres' >/dev/null; then break; fi
    sleep 1
done
for service in identity commerce payments delivery; do
  docker exec "$container" createdb -U postgres "$service"
  docker exec -i "$container" pg_restore --single-transaction --no-owner --no-acl \
    -U postgres -d "$service" < "$source_dir/$service.dump"
  case "$service" in
    identity) tables="users inbox outbox" ;;
    commerce) tables="products carts orders inbox outbox" ;;
    payments|delivery) tables="jobs provider_events inbox outbox" ;;
  esac
  for table in $tables; do
    count=$(docker exec "$container" psql -U postgres -d "$service" -XAt -c "SELECT count(*) FROM $table")
    printf '%s.%s: %s\n' "$service" "$table" "$count"
  done
done
python3 - "$source_dir/rabbitmq.json" <<'PY'
import json
import sys
with open(sys.argv[1]) as file:
    data = json.load(file)
names = {queue["name"] for queue in data["queues"]}
assert {"identity", "commerce", "payments", "delivery"} <= names, names
print("RabbitMQ: определения 4 очередей присутствуют")
PY
