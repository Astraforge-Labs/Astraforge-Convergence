#!/bin/sh
# Blue-green updates on Azure Container Apps. Needs the Azure CLI and a sign-in with az login.
#   release.sh GROUP NAME start STAGE   updates the tables and starts the new release without traffic
#   release.sh GROUP NAME check         tests it at its own address
#   release.sh GROUP NAME switch        sends people and background jobs to it
#   release.sh GROUP NAME return OLD-REVISION   sends them back
# start needs ASTRAFORGE_IMAGE, ASTRAFORGE_RELEASE and POSTGRES_ADMIN_PASSWORD, as docs/AZURE.md explains.
set -eu
group=${1:?group} name=${2:?name} what=${3:?start, check, switch or return}
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
revision() { az containerapp ingress traffic show --resource-group "$group" --name "$name" --query "[?label=='$1' || weight==\`$2\`].revisionName | [0]" --output tsv; }
newest() { az containerapp show --resource-group "$group" --name "$name" --query properties.latestReadyRevisionName --output tsv; }
job() {
  run=$(az containerapp job start --resource-group "$group" --name "$name-$1" --query name --output tsv ${2:+--args $2})
  while :; do
    state=$(az containerapp job execution show --resource-group "$group" --name "$name-$1" --job-execution-name "$run" --query properties.status --output tsv)
    case "$state" in Succeeded) return 0 ;; Failed|Degraded|Stopped) echo "The job $1 failed. Its log is in Log Analytics."; exit 1 ;; esac
    sleep 5
  done
}
case "$what" in
  start)
    stage=${4:?dev, test or production}
    ASTRAFORGE_ACTIVE_REVISION=$(revision active 100); export ASTRAFORGE_ACTIVE_REVISION
    echo "Active now: $ASTRAFORGE_ACTIVE_REVISION"
    job backup
    az deployment group create --resource-group "$group" --parameters "$here/$stage.bicepparam" --output none
    job update
    echo "Started: $(newest). Nobody uses it yet." ;;
  check)
    domain=$(az containerapp show --resource-group "$group" --name "$name" --query properties.configuration.ingress.fqdn --output tsv)
    next="https://$name---next.${domain#*.}"
    curl --fail --silent --show-error --retry 10 --retry-delay 5 --retry-all-errors "$next/health/ready"
    curl --fail --silent --show-error "$next/" | grep -q signin.js
    test "$(curl --silent --output /dev/null --write-out '%{http_code}' "$next/api/projects")" = 401
    echo "The new release answers as it should." ;;
  switch|return)
    to=${4:-$(newest)}
    az containerapp ingress traffic set --resource-group "$group" --name "$name" --revision-weight "$to=100" --output none
    az containerapp revision label add --resource-group "$group" --name "$name" --label active --revision "$to" --yes --output none
    job activate "server activate ${to#"$name"--}"
    echo "Active: $to" ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac
