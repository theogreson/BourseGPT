FROM nginx:1.27-alpine

# openssl: self-signed certificate when none is mounted, and hashing the basic-auth password.
RUN apk add --no-cache openssl

COPY default.conf /etc/nginx/conf.d/default.conf
COPY 40-boursegpt-secrets.sh /docker-entrypoint.d/40-boursegpt-secrets.sh
RUN chmod +x /docker-entrypoint.d/40-boursegpt-secrets.sh && mkdir -p /var/www/certbot
