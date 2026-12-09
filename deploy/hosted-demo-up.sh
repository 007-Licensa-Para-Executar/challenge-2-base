#!/usr/bin/env bash
set -euo pipefail
set +x

CONFIG=${DIARY_HOSTED_DEMO_CONFIG:-/etc/diario-hosted-demo.env}
if [[ -L "$CONFIG" || ! -f "$CONFIG" || ! -r "$CONFIG" ]]; then
  echo "Hosted demo disabled: required private config not found at $CONFIG" >&2
  exit 1
fi
if [[ "$(stat -c '%u:%a' "$CONFIG")" != 0:600 ]]; then
  echo "Hosted demo disabled: config must be root-owned with mode 0600" >&2
  exit 1
fi
# Config is shell-compatible KEY=value; only the VM administrator can modify it.
set -a
# shellcheck disable=SC1090
source "$CONFIG"
set +a
if [[ "${DIARY_HOSTED_DEMO:-}" != 1 ]]; then
  echo "Hosted demo disabled: DIARY_HOSTED_DEMO must equal 1" >&2
  exit 1
fi
for key in DIARY_IMAGE DIARY_HOSTED_ACCESS_USERS CF_ACCESS_TEAM_DOMAIN CF_ACCESS_AUD \
  CLOUDFLARE_TUNNEL_TOKEN; do
  if [[ -z "${!key:-}" ]]; then
    echo "Hosted demo disabled: missing required setting $key" >&2
    exit 1
  fi
done
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
registration_token=/srv/diario-hosted-demo/vault/registration.token
if [[ -L "$registration_token" || ! -f "$registration_token" || ! -r "$registration_token" ]]; then
  echo "Hosted demo disabled: registration token is missing or unreadable." >&2
  exit 1
fi
privacy_uid=$(id -u diario-hosted-privacy)
if [[ "$(stat -c '%u:%a' "$registration_token")" != "$privacy_uid:600" ]]; then
  echo "Hosted demo disabled: registration token must be owned by the privacy service with mode 0600." >&2
  exit 1
fi
if ! grep -Fq '/srv/diario-hosted-demo/vault/registration.token:/app/data/privacy/registration.token:ro' "$SCRIPT_DIR/hosted-demo-compose.yml"; then
  echo "Hosted demo disabled: compose must mount registration.token read-only." >&2
  exit 1
fi
for file in analysis.token demo-patients.json analytics.sqlite3 literature.sqlite3; do
  if [[ ! -s "/srv/diario-hosted-demo/privacy/$file" ]]; then
    echo "Hosted demo disabled: initialize and seed its dedicated privacy directory first." >&2
    exit 1
  fi
done
exec docker compose --env-file "$CONFIG" -f "$SCRIPT_DIR/hosted-demo-compose.yml" up -d
