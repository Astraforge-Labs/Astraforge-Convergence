#!/bin/sh
# Installs or updates AstraForge on one Linux server with systemd. Run as root from the AstraForge folder:
#   ASTRAFORGE_POSTGRES_ADMIN='host=127.0.0.1 user=postgres password=…' deploy/linux/install.sh https://astraforge.example.com
set -eu
url="${1:-}"
here=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 1; }
python=${PYTHON:-python3}
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Python 3.11 or newer is needed. Set PYTHON to its path."; exit 1; }
command -v pg_dump >/dev/null || echo "Note: install the PostgreSQL client tools, so that backups work."

id astraforge >/dev/null 2>&1 || useradd --system --home-dir /var/lib/astraforge --shell /usr/sbin/nologin astraforge
install -d -m 755 /opt/astraforge
[ -d /opt/astraforge/venv ] || "$python" -m venv /opt/astraforge/venv
/opt/astraforge/venv/bin/pip install --quiet --require-hashes -r "$here/requirements-server.txt"
rm -rf /opt/astraforge/app.new
mkdir /opt/astraforge/app.new
(cd "$here" && tar --exclude=.git --exclude=__pycache__ -cf - .) | tar --no-same-owner -xf - -C /opt/astraforge/app.new

run() { (cd "$1" && shift && PYTHONDONTWRITEBYTECODE=1 ASTRAFORGE_DATA=/tmp/astraforge-setup /opt/astraforge/venv/bin/python -m astraforge --config /etc/astraforge "$@"); }
if [ -f /etc/astraforge/astraforge.env ]; then
  systemctl stop astraforge 2>/dev/null || true
  install -d -m 700 /var/backups/astraforge
  run /opt/astraforge/app.new backup "/var/backups/astraforge/before-update-$(date +%Y%m%d-%H%M%S).dump"
  run /opt/astraforge/app.new server update
else
  [ -n "$url" ] || { echo "Give the address people will open, for example https://astraforge.example.com"; exit 1; }
  run /opt/astraforge/app.new server init --url "$url"
  chown astraforge: /etc/astraforge/astraforge.env /etc/astraforge/keys.json
  chmod 755 /etc/astraforge
fi
rm -rf /opt/astraforge/app.old
[ ! -d /opt/astraforge/app ] || mv /opt/astraforge/app /opt/astraforge/app.old
mv /opt/astraforge/app.new /opt/astraforge/app
install -m 644 "$here/deploy/linux/astraforge.service" /etc/systemd/system/astraforge.service
systemctl daemon-reload
systemctl enable --quiet --now astraforge
echo "AstraForge runs on 127.0.0.1:8080. Put your TLS proxy in front of it. The first setup code is in: journalctl -u astraforge"
