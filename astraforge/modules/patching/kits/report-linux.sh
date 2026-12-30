#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Tells AstraForge which updates this machine is missing. It only reads and never installs anything.
#
#   report-linux.sh https://astraforge.example.com/hooks/patching/ID /etc/astraforge/report-key    sends the report
#   report-linux.sh file report.json                                                                writes it to a file
#
# The key file holds the key that AstraForge showed once. Only root should be able to read it (chmod 600).
# It reads the lists that the machine has. Let your machine renew them, or run "apt-get update" or "dnf makecache" before it.
set -eu
[ $# -eq 2 ] || { echo "Usage: $0 ADDRESS KEYFILE   or   $0 file REPORT.json" >&2; exit 2; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT; umask 077
clean() { printf '%s' "$1" | tr -d '"\\\000-\037'; }

system=linux version="" label=Linux
if [ -r /etc/os-release ]; then
  id=$(. /etc/os-release; printf '%s' "${ID:-linux}"); version=$(. /etc/os-release; printf '%s' "${VERSION_ID:-}"); label=$(. /etc/os-release; printf '%s' "${PRETTY_NAME:-Linux}")
  case "$id" in rocky) system=rocky-linux;; amzn) system=amazon-linux;; alpine) system=alpine-linux;; ol) system=oracle-linux;; centos) system=centos-stream;; opensuse*) system=opensuse;; *) system=$id;; esac
fi

: > "$work/updates"  # name|now|to|security, one for each line
if command -v apt-get >/dev/null 2>&1; then
  LC_ALL=C apt-get -s -o Debug::NoLocking=true dist-upgrade 2>/dev/null | sed -n 's/^Inst \([^ ]*\) \[\([^]]*\)\] (\([^ ]*\) \([^)]*\)).*/\1|\2|\3|\4/p' | awk -F'|' '{print $1"|"$2"|"$3"|"(tolower($4) ~ /security/ ? "true" : "false")}' > "$work/updates"
elif command -v dnf >/dev/null 2>&1 || command -v yum >/dev/null 2>&1; then
  tool=$(command -v dnf || command -v yum)
  LC_ALL=C "$tool" -q updateinfo list --security 2>/dev/null | awk '{print $NF}' > "$work/security" || true
  { LC_ALL=C "$tool" -q check-update 2>/dev/null || true; } | awk 'NF==3 && $1 ~ /\./ {print $1, $2}' | while read -r full to; do
    name=${full%.*}; now=$(rpm -q --qf '%{VERSION}-%{RELEASE}\n' "$name" 2>/dev/null | head -n 1) || now=""
    if grep -qF "$name-${to#*:}" "$work/security"; then safe=true; else safe=false; fi
    echo "$name|$now|$to|$safe"
  done > "$work/updates"
elif command -v zypper >/dev/null 2>&1; then
  LC_ALL=C zypper -q --no-refresh list-updates 2>/dev/null | awk -F'|' 'NR>2 && NF>=5 {gsub(/ /,""); print $3"|"$4"|"$5"|false"}' > "$work/updates"
elif command -v apk >/dev/null 2>&1; then
  apk -u list 2>/dev/null | sed -n 's/^\([^ ]*\)-\([0-9][^ ]*\) .*upgradable from: [^ ]*-\([0-9][^]]*\)\].*/\1|\3|\2|false/p' > "$work/updates"
fi

restart=false
if [ -e /var/run/reboot-required ]; then restart=true
elif command -v needs-restarting >/dev/null 2>&1 && ! needs-restarting -r >/dev/null 2>&1; then restart=true; fi

: > "$work/software"
seen() { found=$(printf '%s' "$2" | grep -oE '[0-9]+(\.[0-9]+)+' | head -n 1) || true; if [ -n "$found" ]; then echo "$1|$found" >> "$work/software"; fi; }
for p in postgres /usr/lib/postgresql/*/bin/postgres /usr/pgsql-*/bin/postgres; do if command -v "$p" >/dev/null 2>&1; then seen postgresql "$("$p" --version 2>/dev/null)"; fi; done
if command -v mariadbd >/dev/null 2>&1; then seen mariadb "$(mariadbd --version 2>/dev/null)"; elif command -v mysqld >/dev/null 2>&1; then seen mysql "$(mysqld --version 2>/dev/null)"; fi
if command -v redis-server >/dev/null 2>&1; then seen redis "$(redis-server --version 2>/dev/null)"; fi
if command -v mongod >/dev/null 2>&1; then seen mongodb "$(mongod --version 2>/dev/null | head -n 1)"; fi
if command -v nginx >/dev/null 2>&1; then seen nginx "$(nginx -v 2>&1)"; fi
if command -v node >/dev/null 2>&1; then seen nodejs "$(node --version 2>/dev/null)"; fi
if command -v dockerd >/dev/null 2>&1; then seen docker-engine "$(dockerd --version 2>/dev/null)"; fi

{
  printf '{"system":"%s","version":"%s","label":"%s","restart":%s,"software":[' "$(clean "$system")" "$(clean "$version")" "$(clean "$label")" "$restart"
  sort -u "$work/software" | awk -F'|' '{printf "%s{\"product\":\"%s\",\"version\":\"%s\"}", (NR>1?",":""), $1, $2}'
  printf '],"updates":['
  tr -d '"\\' < "$work/updates" | head -n 3000 | awk -F'|' '{printf "%s{\"name\":\"%s\",\"now\":\"%s\",\"to\":\"%s\",\"security\":%s}", (NR>1?",":""), $1, $2, $3, $4}'
  printf ']}'
} > "$work/report.json"

if [ "$1" = file ]; then cp "$work/report.json" "$2"; echo "The report is in $2."; exit 0; fi
case "$1" in https://*) ;; *) echo "The address has to start with https://" >&2; exit 2;; esac
printf 'header = "X-AstraForge-Key: %s"\n' "$(tr -d '\r\n" ' < "$2")" > "$work/key"  # not on the command line, where others could read it
curl --fail --silent --show-error --max-time 60 --config "$work/key" -H "Content-Type: application/json" --data-binary "@$work/report.json" "$1"
echo "The report was sent."
