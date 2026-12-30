#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# A pipeline asks AstraForge whether this commit may go to this environment now. Any other answer than yes stops the pipeline,
# also when AstraForge cannot be reached. So a run that someone started by hand needs an approved release too.
#
#   sh ask.sh ENVIRONMENT REPOSITORY COMMIT
#
# ASTRAFORGE_URL                                      such as https://astraforge.example.com
# ASTRAFORGE_CLIENT_ID and ASTRAFORGE_CLIENT_SECRET   of a service account with the right "Start a pipeline", or
# ASTRAFORGE_TOKEN                                    a token of a person with that right
# It prints the id of the release. Report the end with: sh ask.sh done|failed RELEASE
set -eu
[ $# -ge 2 ] || { echo "Usage: $0 ENVIRONMENT REPOSITORY COMMIT, or $0 done|failed RELEASE" >&2; exit 2; }
: "${ASTRAFORGE_URL:?Set ASTRAFORGE_URL}"
for value in "$@"; do case "$value" in *[\"\\]*) echo "A value contains a character that is not allowed." >&2; exit 2;; esac; done
send() { curl --silent --show-error --max-time 60 --write-out '\n%{http_code}' "$@"; }
if [ -z "${ASTRAFORGE_TOKEN:-}" ]; then
  : "${ASTRAFORGE_CLIENT_ID:?Set ASTRAFORGE_CLIENT_ID and ASTRAFORGE_CLIENT_SECRET, or ASTRAFORGE_TOKEN}" "${ASTRAFORGE_CLIENT_SECRET:?Set ASTRAFORGE_CLIENT_SECRET}"
  answer=$(printf 'grant_type=client_credentials&client_id=%s&client_secret=%s' "$ASTRAFORGE_CLIENT_ID" "$ASTRAFORGE_CLIENT_SECRET" | send --data-binary @- "$ASTRAFORGE_URL/oauth/token") || { echo "AstraForge cannot be reached, so nothing is released." >&2; exit 1; }
  ASTRAFORGE_TOKEN=$(printf '%s' "$answer" | sed -n 's/.*"access_token": *"\([^"]*\)".*/\1/p')
  [ -n "$ASTRAFORGE_TOKEN" ] || { echo "AstraForge did not accept the service account, so nothing is released." >&2; exit 1; }
fi
case "$1" in
  done|failed) path="/api/v1/releases/$2/finish"; body=$(printf '{"result": "%s"}' "$1");;
  *) [ $# -eq 3 ] || { echo "Name the environment, the repository and the commit." >&2; exit 2; }
     path="/api/v1/releases/go"; body=$(printf '{"environment": "%s", "repo": "%s", "commit": "%s"}' "$1" "$2" "$3");;
esac
# The token goes in through a file descriptor, so that it is not in the list of processes.
answer=$(printf 'header = "Authorization: Bearer %s"\n' "$ASTRAFORGE_TOKEN" | send --config - --header 'Content-Type: application/json' --data "$body" "$ASTRAFORGE_URL$path") || { echo "AstraForge cannot be reached, so nothing is released." >&2; exit 1; }
code=$(printf '%s' "$answer" | tail -n 1)
text=$(printf '%s' "$answer" | sed '$d')
if [ "$code" != 200 ]; then echo "Stopped: $(printf '%s' "$text" | sed -n 's/.*"error": *"\([^"]*\)".*/\1/p') ($code)" >&2; exit 1; fi
printf '%s\n' "$text" | sed -n 's/.*"release": *"\([0-9a-f]*\)".*/\1/p'
