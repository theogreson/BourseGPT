#!/bin/sh
# Runs before Nginx starts (nginx image entrypoint). Fails closed: no credentials -> no server.
set -eu

CERT_DIR=/etc/nginx/certs

# 1. TLS certificate. A real one (Let's Encrypt) is mounted on the server; locally a self-signed one is made.
if [ ! -s "$CERT_DIR/fullchain.pem" ] || [ ! -s "$CERT_DIR/privkey.pem" ]; then
    echo "boursegpt: no certificate in $CERT_DIR, generating a self-signed one for ${SERVER_NAME:-localhost}"
    mkdir -p "$CERT_DIR"
    openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
        -subj "/CN=${SERVER_NAME:-localhost}" \
        -addext "subjectAltName=DNS:${SERVER_NAME:-localhost}" \
        -keyout "$CERT_DIR/privkey.pem" -out "$CERT_DIR/fullchain.pem" 2>/dev/null
fi

# 2. Basic-auth user, from the environment (.env). Refuse to start without it.
if [ -z "${BASIC_AUTH_USER:-}" ] || [ -z "${BASIC_AUTH_PASSWORD:-}" ]; then
    echo "boursegpt: BASIC_AUTH_USER and BASIC_AUTH_PASSWORD must be set; refusing to start without a login." >&2
    exit 1
fi
printf '%s:%s\n' "$BASIC_AUTH_USER" "$(openssl passwd -apr1 "$BASIC_AUTH_PASSWORD")" > /etc/nginx/.htpasswd
chmod 640 /etc/nginx/.htpasswd
chgrp nginx /etc/nginx/.htpasswd
