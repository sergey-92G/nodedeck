#!/usr/bin/env bash
set -euo pipefail
umask 077

usage() {
    printf 'Usage: bash install.sh [directory [image [port]]]\n'
}

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
esac
if (( $# > 3 )); then
    usage >&2
    exit 2
fi

fail() {
    printf 'NodeDeck: %s\n' "$1" >&2
    exit 1
}

data_home=${XDG_DATA_HOME:-$HOME/.local/share}
directory=${1:-"$data_home/nodedeck"}
if [[ $# -eq 0 && ! -e $directory && -f $data_home/netdash/compose.yaml && -f $data_home/netdash/.env ]]; then
    directory=$data_home/netdash
fi
image=${2:-ghcr.io/sergey-92g/nodedeck:main}
port=${3:-18787}
[[ $image =~ ^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9_][A-Za-z0-9_.-]*|@sha256:[a-f0-9]{64})$ ]] ||
    fail "specify an image with a tag or SHA-256 digest"
[[ $port =~ ^[1-9][0-9]{0,4}$ ]] && (( port <= 65535 )) ||
    fail "port must be in the range 1–65535"
command -v flock >/dev/null || fail "flock is required"
docker compose version >/dev/null || fail "Docker Compose v2 is required"
docker info >/dev/null || fail "the Docker daemon must be accessible"

mkdir -p -- "$directory"
cd -- "$directory"
exec 9> .netdash-install.lock
flock 9

expected=$(mktemp .netdash-compose.XXXXXX)
trap 'rm -f -- "$expected" "${config_tmp:-}"' EXIT
cat > "$expected" <<'YAML'
services:
  netdash:
    image: "${NETDASH_IMAGE:?Set NETDASH_IMAGE in .env}"
    restart: unless-stopped
    ports:
      - "127.0.0.1:${NETDASH_HOST_PORT:?Set NETDASH_HOST_PORT in .env}:18787"
    environment:
      NETDASH_SCAN_DISABLED: "${NETDASH_SCAN_DISABLED:-true}"
      NETDASH_SCAN_CIDR: "${NETDASH_SCAN_CIDR:-}"
      NETDASH_STARTUP_ENRICH_ENABLED: "${NETDASH_STARTUP_ENRICH_ENABLED:-false}"
      NETDASH_NETWORK_WAN_LOOKUP: "${NETDASH_NETWORK_WAN_LOOKUP:-false}"
    volumes:
      - netdash-data:/data

volumes:
  netdash-data:
YAML

compose_file=compose.yaml
for file in "$compose_file" .env; do
    [[ ! -L $file && ( ! -e $file || -f $file ) ]] || fail "$file must be a regular file"
done
if [[ -e $compose_file ]] && ! cmp -s -- "$expected" "$compose_file"; then
    fail "compose.yaml is managed separately; use a dedicated installation directory"
fi
if [[ -e .env && ! -f $compose_file ]]; then
    fail "the directory already has a separate .env"
fi
if [[ -f .env && $# -gt 1 ]]; then
    fail "an installation already exists; rerun with the directory only or edit its .env"
fi
if [[ ! -e $compose_file ]]; then
    mv -- "$expected" "$compose_file"
fi
if [[ ! -f .env ]]; then
    project_hash=$(printf '%s' "$(pwd -P)" | sha256sum)
    config_tmp=$(mktemp .netdash-env.XXXXXX)
    printf 'COMPOSE_PROJECT_NAME=netdash-%s\nNETDASH_IMAGE=%s\nNETDASH_HOST_PORT=%s\n' \
        "${project_hash:0:16}" "$image" "$port" > "$config_tmp"
    mv -- "$config_tmp" .env
fi

unset COMPOSE_PROJECT_NAME NETDASH_IMAGE NETDASH_HOST_PORT NETDASH_SCAN_DISABLED \
    NETDASH_SCAN_CIDR NETDASH_STARTUP_ENRICH_ENABLED NETDASH_NETWORK_WAN_LOOKUP
compose=(docker compose --env-file .env -f "$compose_file")
"${compose[@]}" up -d --pull missing --wait --wait-timeout 150
"${compose[@]}" port netdash 18787
printf 'Open the displayed HTTP address with /ui/ to finish setup.\n'
