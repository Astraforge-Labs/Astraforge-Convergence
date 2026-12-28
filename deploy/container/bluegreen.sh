#!/bin/sh
# Updates AstraForge without a pause. The new version runs beside the old one until you are sure.
#   sh bluegreen.sh start VERSION   backs up, updates the tables, starts the image astraforge:VERSION beside the old one
#   sh bluegreen.sh check           tests the new version before anyone uses it
#   sh bluegreen.sh switch          sends people and background jobs to the new version
#   sh bluegreen.sh return          sends them back to the old version
#   sh bluegreen.sh finish          makes the new version the normal one and stops the old one
set -eu
cd "$(dirname -- "$0")"
touch .env
get() { sed -n "s/^$1=//p" .env | tail -1; }
set_value() { grep -v "^$1=" .env > .env.new || true; [ -z "$2" ] || echo "$1=$2" >> .env.new; cat .env.new > .env; rm .env.new; }
old=$(get ASTRAFORGE_VERSION); old=${old:-local}
next=$(get ASTRAFORGE_NEXT)
to() {  # service release
  printf 'reverse_proxy %s:8080 {\n\tflush_interval -1 # answers from AI models arrive while they are written\n}\n' "$1" > upstream/active.caddy
  docker compose exec -T proxy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
  docker compose run --rm admin server activate "$2"
}
case "${1:-}" in
  start)
    [ -n "${2:-}" ] || { echo "Name the version to start."; exit 1; }
    docker image inspect "astraforge:$2" >/dev/null
    docker compose run --rm admin server activate "$old"          # the new version must not touch jobs yet
    docker compose run --rm admin backup "/backups/before-$2-{date}.dump"
    set_value ASTRAFORGE_NEXT "$2"
    ASTRAFORGE_VERSION=$2 docker compose run --rm admin server update
    docker compose --profile next up --detach --wait app-next ;;
  check)
    docker compose --profile next exec -T app-next python -c "
import urllib.request as u, urllib.error as e
u.urlopen('http://app-next:8080/health/ready', timeout=5)
page = u.urlopen('http://app-next:8080/', timeout=5).read()
assert b'signin.js' in page, 'The sign-in page does not load.'
try:
    u.urlopen('http://app-next:8080/api/projects', timeout=5)
    raise SystemExit('The API answers without a sign-in.')
except e.HTTPError as x:
    assert x.code == 401, x.code
print('The new version answers as it should.')" ;;
  switch) [ -n "$next" ] || { echo "Start a new version first."; exit 1; }; to app-next "$next" ;;
  return) to app "$old" ;;
  finish)
    grep -q app-next upstream/active.caddy || { echo "Switch to the new version first."; exit 1; }
    set_value ASTRAFORGE_VERSION "$next"
    docker compose up --detach --wait --no-deps app
    to app "$next"
    docker compose --profile next rm --stop --force app-next
    set_value ASTRAFORGE_NEXT "" ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac
