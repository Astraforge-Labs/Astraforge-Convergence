#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Stops a pipeline as long as a <<PLACEHOLDER>> is left in one of the files. Lines that are only a comment do not count.
set -eu
[ $# -gt 0 ] || { echo "Usage: $0 FILE..." >&2; exit 2; }
left=0
for file in "$@"; do
  [ -f "$file" ] || { echo "$file was not found." >&2; exit 2; }
  found=$(grep -n '<<[A-Z][A-Z0-9_]*>>' "$file" | grep -v '^[0-9]*:[[:space:]]*#' || true)
  if [ -n "$found" ]; then left=1; echo "Replace these in $file first:" >&2; echo "$found" >&2; fi
done
[ "$left" = 0 ] || exit 1
echo "Every placeholder is filled in."
