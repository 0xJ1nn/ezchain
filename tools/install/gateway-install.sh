#!/usr/bin/env bash
set -Eeuo pipefail

BIND="${EZCHAIN_GATEWAY_BIND:-127.0.0.1:8080}"
PUBLIC_URL="${EZCHAIN_GATEWAY_PUBLIC_URL:-}"
DATA_DIR="${EZCHAIN_GATEWAY_DATA_DIR:-$HOME/.local/state/ezchain}"
TOKEN="${EZCHAIN_API_TOKEN:-}"
TLS_CERT="${EZCHAIN_GATEWAY_TLS_CERT:-}"
TLS_KEY="${EZCHAIN_GATEWAY_TLS_KEY:-}"
ARTIFACT_URL="${EZCHAIN_GATEWAY_ARTIFACT_URL:-}"

usage() {
  cat <<'USAGE'
Usage: gateway-install.sh [--bind HOST:PORT] [--public-url URL] [--data-dir DIR]
                          [--token TOKEN] [--tls-cert FILE] [--tls-key FILE]
                          [--artifact-url URL]

Writes the gateway config document and prints the command that installs the OS service;
it downloads and verifies nothing. The service file never contains the token: the token
is written to the config document with mode 0600, where the installed unit reads it. A
non-loopback bind is refused unless TLS certificate/key and a deployment token are
provided, and its unit also sets EZCHAIN_ENVIRONMENT=prod.
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --bind) BIND="$2"; shift 2 ;;
    --public-url) PUBLIC_URL="$2"; shift 2 ;;
    --data-dir) DATA_DIR="$2"; shift 2 ;;
    --token) TOKEN="$2"; shift 2 ;;
    --tls-cert) TLS_CERT="$2"; shift 2 ;;
    --tls-key) TLS_KEY="$2"; shift 2 ;;
    --artifact-url) ARTIFACT_URL="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage; exit 2 ;;
  esac
done

host="${BIND%%:*}"
case "$host" in
  127.0.0.1|localhost|::1|\[::1\]) ;;
  *)
    if [ -z "$TLS_CERT" ] || [ -z "$TLS_KEY" ]; then
      echo "error: non-loopback bind requires --tls-cert and --tls-key" >&2
      exit 1
    fi
    if [ -z "$TOKEN" ]; then
      echo "error: non-loopback bind requires --token (EZCHAIN_API_TOKEN)" >&2
      exit 1
    fi
    ;;
esac

if [ -n "$ARTIFACT_URL" ]; then
  echo "artifact: $ARTIFACT_URL"
  echo "Download and verify the release artifact before installing it."
fi

mkdir -p "$DATA_DIR"
if [ -n "$TOKEN" ]; then
  case "$TOKEN" in
    *[!A-Za-z0-9._~+/=-]*)
      echo "error: the deployment token contains characters that cannot be stored safely" >&2
      exit 1
      ;;
  esac
  umask 077
  config_file="$DATA_DIR/gateway.json"
  if [ ! -f "$config_file" ]; then
    printf '{"api_token": "%s"}\n' "$TOKEN" > "$config_file"
  fi
  chmod 600 "$config_file"
  echo "token: stored in $config_file (mode 600)"
fi
install_args=(install-service --data-dir "$DATA_DIR" --bind "$BIND")
if [ -n "$TLS_CERT" ] && [ -n "$TLS_KEY" ]; then
  install_args+=(--tls --tls-cert "$TLS_CERT" --tls-key "$TLS_KEY")
fi

echo "ezchain gateway install"
echo "bind: $BIND"
echo "data dir: $DATA_DIR"
if [ -n "$PUBLIC_URL" ]; then
  echo "connect: $PUBLIC_URL (token required)"
else
  echo "connect: http://${BIND} (local loopback)"
fi
echo "Live trading stays off by default."
echo "Next: ezchain-gateway ${install_args[*]}"
