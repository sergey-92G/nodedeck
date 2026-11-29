#!/bin/sh
set -e

echo "================================================================"
echo " NodeDeck container entrypoint"

echo " LISTEN_PORT=${NETDASH_LISTEN_PORT:-configured/default}"
echo "================================================================"

# Homelab: persist NETDASH_SECRET_KEY on the data volume (/data/.secret).
SECRET_FILE="${NETDASH_DATA_DIR:-/data}/.secret"
umask 077
mkdir -p "$(dirname "$SECRET_FILE")"

if [ -f "$SECRET_FILE" ]; then
  NETDASH_SECRET_KEY="$(tr -d '\r\n' < "$SECRET_FILE")"
  export NETDASH_SECRET_KEY
  echo "NodeDeck entrypoint: loaded NETDASH_SECRET_KEY from /data/.secret"
elif [ -n "${NETDASH_SECRET_KEY:-}" ]; then
  printf '%s' "$NETDASH_SECRET_KEY" > "$SECRET_FILE"
  echo "NodeDeck entrypoint: saved NETDASH_SECRET_KEY from env to /data/.secret"
else
  NETDASH_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
  export NETDASH_SECRET_KEY
  printf '%s' "$NETDASH_SECRET_KEY" > "$SECRET_FILE"
  echo "NodeDeck entrypoint: WARNING — generated NETDASH_SECRET_KEY to /data/.secret"
fi

echo "NodeDeck entrypoint: starting python run.py on port ${NETDASH_LISTEN_PORT:-configured/default}"
exec python run.py
