#!/bin/sh
# Starts the server edition in containers, and sets it up the first time.
#   sh deploy/container/start.sh                         on this computer only, at https://localhost
#   sh deploy/container/start.sh astraforge.example.com  for a team, at a name that leads to this server
set -eu
cd "$(dirname -- "$0")"
say() { printf '\n%s\n' "$*"; }
stop() { printf '\n%s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || stop "Docker is not installed. Get it from https://docs.docker.com/get-docker/ and run this again."
docker info >/dev/null 2>&1 || stop "Docker is installed, but it is not running, or you may not use it. Start it and run this again."
docker compose version >/dev/null 2>&1 || stop "The Compose plugin of Docker is missing. See https://docs.docker.com/compose/install/"

if [ -f .env ]; then
  host=$(sed -n 's/^ASTRAFORGE_HOST=//p' .env)
  [ -z "${1:-}" ] || [ "$1" = "$host" ] || stop "This server is set up as $host. Its address is in deploy/container/.env and cannot be changed here."
else
  host=${1:-localhost}
  printf 'ASTRAFORGE_HOST=%s\n' "$host" > .env
  [ "$host" != localhost ] || printf 'ASTRAFORGE_ADDRESS=127.0.0.1\n' >> .env   # nobody else can reach it
fi
if [ ! -f secrets/postgres_password ]; then
  mkdir -p secrets && chmod 700 secrets
  od -An -N24 -tx1 /dev/urandom | tr -d ' \n' > secrets/postgres_password
  chmod 644 secrets/postgres_password   # the folder protects it
fi
mkdir -p backups

say "Building AstraForge. The first time takes a few minutes."
docker compose build --quiet app
docker run --rm --user 0 --entrypoint sh --volume "$PWD/backups:/backups" "astraforge:${ASTRAFORGE_VERSION:-local}" \
  -c 'chown 10001 /backups && chmod 700 /backups' || say "The folder backups could not be handed to the app. A backup may not work yet."
if ! docker compose run --rm -T --entrypoint sh setup -c 'test -f /config/astraforge.env' >/dev/null 2>&1; then
  say "Setting up the database."
  docker compose run --rm -T setup
elif docker compose run --rm -T admin server check 2>&1 | grep -q 'older than this version'; then
  say "This is a newer version. Saving a backup in deploy/container/backups, then updating the database."
  docker compose run --rm -T admin backup "/backups/before-update-$(date +%Y%m%d-%H%M%S).dump"
  docker compose run --rm -T admin server update
fi
docker compose up --detach --wait

say "AstraForge runs at https://$host"
[ "$host" != localhost ] || echo "Your browser warns about the certificate, because it was made on this computer. Continue to the page."
code=$(docker compose logs --no-log-prefix app | grep -A1 '/#setup' | tail -n 1)
[ -z "$code" ] || say "First time here? Open https://$host/#setup and enter this code: $code"
say "Stop it:  docker compose --project-directory deploy/container stop
Start it: run this script again. Your data stays."
