#!/bin/sh
# certbot deploy hook (VM1): runs after every successful issue/renewal.
# Copies the certificate where the nginx container reads it, then reloads nginx (no downtime).
# Installed as /usr/local/sbin/boursegpt-cert-deploy (passed to certbot with --deploy-hook).
set -eu
SRC=${RENEWED_LINEAGE:?run by certbot}
DST=/opt/boursegpt-certs

install -d -m 0750 "$DST"
install -m 0644 "$SRC/fullchain.pem" "$DST/fullchain.pem.new"
install -m 0600 "$SRC/privkey.pem" "$DST/privkey.pem.new"
mv -f "$DST/fullchain.pem.new" "$DST/fullchain.pem"
mv -f "$DST/privkey.pem.new" "$DST/privkey.pem"

docker exec boursegpt-nginx-1 nginx -t -q
docker exec boursegpt-nginx-1 nginx -s reload
echo "boursegpt: certificate from $SRC installed, nginx reloaded"
