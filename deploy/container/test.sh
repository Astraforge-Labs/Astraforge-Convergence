#!/bin/sh
# Installs with containers, makes a backup and restores it. Only for a test machine: it removes all AstraForge volumes.
set -eux
cd "$(dirname -- "$0")"
[ "${CI:-}" = true ] || { echo "This deletes the AstraForge volumes on this machine. Set CI=true to run it."; exit 1; }
trap 'docker compose ps -a; docker compose logs --tail 60 app proxy' EXIT
docker compose --profile admin down --volumes >/dev/null 2>&1 || true
install -d -m 700 secrets
openssl rand -hex 24 > secrets/postgres_password
chmod 644 secrets/postgres_password
sudo install -d -o 10001 -m 700 backups
echo 'ASTRAFORGE_HOST=localhost' > .env
docker compose build --quiet app
docker compose run --rm setup
docker compose up --detach --wait
ready() { curl --silent --show-error --insecure --fail --retry 20 --retry-delay 2 --retry-all-errors https://localhost/health/ready; }
ready
curl --silent --insecure https://localhost/ | grep signin.js
test "$(curl --silent --insecure --output /dev/null --write-out '%{http_code}' https://localhost/api/projects)" = 401
docker compose logs app | grep '/#setup'
docker compose exec -T app sh -c '! ls /owner/owner.env && ! touch /app/x'
docker compose run --rm admin server check
docker compose run --rm admin backup /backups/one.dump
docker compose stop app
docker compose exec -T postgres psql -U postgres -d astraforge -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public AUTHORIZATION pg_database_owner'
docker compose run --rm admin restore /backups/one.dump
docker compose up --detach --wait
ready
