#!/bin/sh
# Starts Keycloak with a certificate for this machine and runs test.py. Only for a test machine.
set -eux
cd "$(dirname -- "$0")"
work=$(mktemp -d)
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext 'subjectAltName=DNS:localhost' -addext 'basicConstraints=critical,CA:TRUE' -keyout "$work/key.pem" -out "$work/cert.pem"
chmod 755 "$work"; chmod 644 "$work"/*
docker run --detach --name keycloak-test --network host -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=test-only -v "$work:/certs:ro" -v "$PWD/realm.json:/opt/keycloak/data/import/realm.json:ro" \
  quay.io/keycloak/keycloak:26.4 start-dev --import-realm --https-certificate-file=/certs/cert.pem --https-certificate-key-file=/certs/key.pem --truststore-paths=/certs/cert.pem --hostname=https://localhost:8443
trap 'docker logs --tail 60 keycloak-test; docker rm --force keycloak-test' EXIT
curl --silent --show-error --fail --cacert "$work/cert.pem" --retry 60 --retry-delay 2 --retry-all-errors --output /dev/null https://localhost:8443/realms/astraforge/.well-known/openid-configuration
SSL_CERT_FILE="$work/cert.pem" python3 test.py
