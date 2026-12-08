#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/bootstrap.py
docker compose build
services=(identity commerce payments delivery)
docker compose up -d --wait pg-identity pg-commerce pg-payments pg-delivery
db_sql() {
    docker compose exec -T "pg-$1" psql -XAt -v ON_ERROR_STOP=1 -U postgres -d "$1" -c "$2"
}
for service in "${services[@]}"; do
    # Fresh installations have no version table.
    exists=$(db_sql "$service" "SELECT to_regclass('public.alembic_version') IS NOT NULL")
    [[ "$exists" == t ]] || continue
    previous=$(db_sql "$service" "SELECT version_num FROM alembic_version")
    if [[ -n "$previous" && "$previous" != "${service}_rel_0001" ]]; then
        docker compose stop gateway "${services[@]}"
        docker compose run --rm --no-deps --entrypoint /bin/sh backup /backup-databases.sh
        break
    fi
done
docker compose up -d --wait --wait-timeout 240 gateway mailpit backup
docker compose up -d --no-deps --force-recreate --wait --wait-timeout 45 gateway
