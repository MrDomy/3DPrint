#!/bin/sh
set -eu

MODE="${NGINX_MODE:-http}"
export SERVER_NAME="${SERVER_NAME:-_}"
export BACKEND_HOST="${BACKEND_HOST:-backend}"
FIRST_SERVER="${SERVER_NAME%% *}"
export SSL_CERT_DOMAIN="${SSL_CERT_DOMAIN:-$FIRST_SERVER}"

case "$MODE" in
  http)
    TEMPLATE="/etc/nginx/custom-templates/nginx-http.conf.template"
    ;;
  https)
    CERT_DIR="/etc/letsencrypt/live/${SSL_CERT_DOMAIN}"
    if [ ! -f "${CERT_DIR}/fullchain.pem" ] || [ ! -f "${CERT_DIR}/privkey.pem" ]; then
      echo "ERROR: TLS certificates not found in ${CERT_DIR} for NGINX_MODE=https" >&2
      exit 1
    fi
    TEMPLATE="/etc/nginx/custom-templates/nginx-https.conf.template"
    ;;
  *)
    echo "ERROR: Unknown NGINX_MODE='$MODE' (expected 'http' or 'https')" >&2
    exit 1
    ;;
esac

envsubst '${SERVER_NAME} ${SSL_CERT_DOMAIN} ${BACKEND_HOST}' < "$TEMPLATE" > /etc/nginx/conf.d/default.conf
exec "$@"
