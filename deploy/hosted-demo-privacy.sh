#!/usr/bin/env bash
set -euo pipefail
set +x

# Run as root from a trusted checkout installed under /opt on the Ubuntu VM.
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
base=/srv/diario-hosted-demo
service=diario-hosted-privacy
python=/opt/diario-hosted-demo/venv/bin/python

if [[ "$EUID" != 0 || "$repo" != /opt/diario-hosted-demo/app ]]; then
  echo "Run as root from /opt/diario-hosted-demo/app." >&2
  exit 1
fi
umask 077
install -d -m 0755 "$base"
install -d -m 0700 "$base/privacy"
cd "$repo"

provision_service() {
  if ss -ltnH 'sport = :8001' | read -r _; then
    echo "Port 8001 is in use. Identify the existing privacy service before continuing." >&2
    exit 1
  fi

  apt-get install -y --no-upgrade --no-install-recommends python3.12-venv
  python3.12 -m venv "$(dirname "$(dirname "$python")")"
  constraints=$(mktemp)
  trap 'rm -f "$constraints"' EXIT
  "$python" - "$repo/uv.lock" >"$constraints" <<'PY'
import sys
import tomllib

with open(sys.argv[1], "rb") as lock_file:
    packages = tomllib.load(lock_file)["package"]
for package in packages:
    if "registry" in package.get("source", {}):
        print(f'{package["name"]}=={package["version"]}')
PY
  "$python" -m pip install --disable-pip-version-check -c "$constraints" \
    cryptography fastapi httpx presidio-analyzer pydantic spacy uvicorn
  "$python" -m pip install --disable-pip-version-check --no-deps \
    https://github.com/explosion/spacy-models/releases/download/pt_core_news_lg-3.8.0/pt_core_news_lg-3.8.0-py3-none-any.whl
  model=$("$python" -c 'import pt_core_news_lg as m; from pathlib import Path; print(Path(m.__file__).parent / "pt_core_news_lg-3.8.0")')
  "$python" -m pip check

  if ! id "$service" >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin "$service"
  fi
  umask 077
  install -d -m 0700 -o "$service" -g "$service" "$base/vault"
  runuser -u "$service" -- "$python" -m privacy --directory "$base/vault" init

  cat >"/etc/systemd/system/$service.service" <<UNIT
[Unit]
Description=Privacy API for the hosted synthetic diary
After=network.target

[Service]
User=$service
Group=$service
WorkingDirectory=$repo
Environment=PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
ExecStart=$python -m privacy --directory $base/vault --port 8001 serve --model-path $model
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=$base/vault
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl start "$service"
}

if ! systemctl is-active --quiet "$service"; then
  provision_service
fi

for attempt in $(seq 1 90); do
  status=$(curl --noproxy '*' --max-time 2 -s -o /dev/null -w '%{http_code}' \
    -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8001/v1/redact-topic || true)
  if [[ "$status" == 401 ]]; then
    runuser -u "$service" -- "$python" -m privacy --directory "$base/vault" register-demo >/dev/null
    install -m 0600 "$base/vault/analysis.token" "$base/privacy/analysis.token"
    install -m 0600 "$base/vault/demo-patients.json" "$base/privacy/demo-patients.json"
    systemctl enable "$service"
    exit 0
  fi
  sleep 2
done

echo "The hosted privacy API did not respond on loopback." >&2
exit 1
