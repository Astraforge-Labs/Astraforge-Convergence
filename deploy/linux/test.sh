#!/bin/sh
# Installs on a test machine with systemd, updates, makes a backup and restores it.
set -eux
[ "${CI:-}" = true ] || [ -n "${SUDO_USER:-}" ] || { echo "Only for a test machine."; exit 1; }
cd "$(dirname -- "$0")/../.."
systemctl start postgresql
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'test-only'"
export ASTRAFORGE_POSTGRES_ADMIN='host=127.0.0.1 user=postgres password=test-only'
ready() { curl --silent --show-error --fail --retry 20 --retry-delay 1 --retry-all-errors http://127.0.0.1:8080/health/ready; }
sh deploy/linux/install.sh https://astraforge.example.com
ready
journalctl -u astraforge --no-pager | grep '/#setup'
sudo -u astraforge test ! -r /etc/astraforge/owner.env
curl --silent -H 'Host: astraforge.example.com' http://127.0.0.1:8080/ | grep signin.js
sh deploy/linux/install.sh          # the same command updates
ready
ls -l /var/backups/astraforge
cd /opt/astraforge/app
tool() { /opt/astraforge/venv/bin/python -B -m astraforge --config /etc/astraforge "$@"; }
tool server check
tool backup /var/backups/astraforge/one.dump
systemctl stop astraforge
sudo -u postgres psql -d astraforge -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public AUTHORIZATION pg_database_owner'
tool restore /var/backups/astraforge/one.dump
systemctl start astraforge
ready
systemctl stop astraforge
journalctl -u astraforge --no-pager | grep 'AstraForge stopped'
