#!/bin/sh
# Builds the Azure files without an Azure account. Any warning fails, and so does anything that looks like a key.
set -eu
cd "$(dirname -- "$0")"
command -v bicep >/dev/null || { az bicep install; PATH="$HOME/.azure/bin:$PATH"; }
bicep --version
export ASTRAFORGE_IMAGE=example.azurecr.io/astraforge:test ASTRAFORGE_REGISTRY=example ASTRAFORGE_RELEASE=v1 POSTGRES_ADMIN_PASSWORD=only-for-this-build-0123456789
out=$(mktemp -d)
failed=0
bicep build main.bicep --outfile "$out/main.json" 2>"$out/notes" || failed=1
for stage in dev test production; do bicep build-params "$stage.bicepparam" --outfile "$out/$stage.json" 2>>"$out/notes" || failed=1; done
sort -u "$out/notes"
grep -Eq 'Warning|Error' "$out/notes" && failed=1
grep -nEi '(password|secret|accountkey)[^a-z]*[:=] *.[A-Za-z0-9+/]{16,}' ./*.bicepparam | grep -v readEnvironmentVariable && failed=1
[ "$failed" = 0 ] || exit 1
python3 - "$out/main.json" <<'PY'
import json, sys
found = []
def look(items):
    for r in (items.values() if isinstance(items, dict) else items):
        found.append(r)
        look(r.get("resources", []))
look(json.load(open(sys.argv[1]))["resources"])
kinds = {r["type"]: r for r in found if "type" in r}
for kind in ("Microsoft.KeyVault/vaults", "Microsoft.Storage/storageAccounts"):
    assert kinds[kind]["properties"]["publicNetworkAccess"] == "Disabled", kind
assert kinds["Microsoft.DBforPostgreSQL/flexibleServers"]["properties"]["network"]["publicNetworkAccess"] == "Disabled"
print(len(found), "resources. The database, the key vault and the storage have no public address.")
PY
