#!/usr/bin/env bash
set -euo pipefail
set +x

: "${RESOURCE_GROUP:?Set RESOURCE_GROUP}"
: "${VM_NAME:?Set VM_NAME}"
: "${IMAGE:?Set IMAGE}"
: "${AZURE_LOCATION:?Set AZURE_LOCATION}"
: "${GHCR_TOKEN:?Set GHCR_TOKEN}"
: "${GHCR_USER:?Set GHCR_USER}"

if [[ "$IMAGE" != *@sha256:* ]]; then
  echo 'Production promotion requires an immutable image digest.' >&2
  exit 1
fi

script=$(cat <<'REMOTE'
#!/usr/bin/env bash
set -euo pipefail
set +x
image="$PRODUCTION_IMAGE"
user="$PRODUCTION_GHCR_USER"
token="$PRODUCTION_GHCR_TOKEN"
unset PRODUCTION_GHCR_TOKEN
config=/etc/diario-hosted-demo.env
compose=/opt/diario-hosted-demo/app/deploy/hosted-demo-compose.yml
service=diario-hosted-demo
volume=diario_hosted_demo_auth
backup_root=/srv/diario-hosted-demo/backups
compose_backup=
compose_replaced=false
privacy_source_backup=
privacy_sources_replaced=false
candidate_container=
candidate_dir=
candidate_started=false
retention_stage=
pull_log=
compose_tmp=
phase=preflight
DOCKER_CONFIG=$(mktemp -d)
export DOCKER_CONFIG

die() { echo "$1" >&2; exit 1; }
exec 9>/run/lock/diario-hosted-demo-production.lock
flock -n 9 || die 'Another hosted production promotion is running.'

restore_previous() {
  code=$?
  if [ "$code" -ne 0 ]; then printf "Production phase failed: %s\n" "$phase" >&2; fi
  if [ -n "$candidate_container" ]; then docker rm -f "$candidate_container" >/dev/null 2>&1 || true; fi
  if [ -n "$candidate_dir" ]; then rm -rf "$candidate_dir"; fi
  if [ -n "$retention_stage" ]; then rm -f "$retention_stage"; fi
  if [ -n "$pull_log" ]; then rm -f "$pull_log"; fi
  if [ -n "$compose_tmp" ]; then rm -f "$compose_tmp"; fi
  docker logout ghcr.io >/dev/null 2>&1 || true
  rmdir "$DOCKER_CONFIG" 2>/dev/null || true
  if [ "$code" -ne 0 ] && [ "$compose_replaced" = true ] && [ -f "$compose_backup" ]; then
    install -o root -g root -m 0644 "$compose_backup" "$compose"
  fi
  if [ "$code" -ne 0 ] && [ "$privacy_sources_replaced" = true ] && [ -n "$privacy_source_backup" ]; then
    install -o root -g root -m 0644 "$privacy_source_backup/server.py" /opt/diario-hosted-demo/app/privacy/server.py
    install -o root -g root -m 0644 "$privacy_source_backup/__main__.py" /opt/diario-hosted-demo/app/privacy/__main__.py
    systemctl restart diario-hosted-privacy >/dev/null 2>&1 || true
    echo 'Prior privacy service sources were restored.' >&2
  fi
  if [ "$code" -ne 0 ] && [ "$candidate_started" = true ] && [ -n "${previous_image:-}" ]; then
    echo 'Production promotion failed; restoring the prior image.' >&2
    if DIARY_IMAGE="$previous_image" docker compose --env-file "$config" -f "$compose" up -d --no-deps "$service" >/dev/null &&
       [ "$(docker inspect --format '{{.Image}}' "$service" 2>/dev/null || true)" = "$(docker image inspect --format '{{.Id}}' "$previous_image" 2>/dev/null || true)" ] &&
       curl --max-time 10 -fsS http://127.0.0.1:3001/api/health >/dev/null; then
      echo 'Previous production image restored and healthy.' >&2
    else
      echo 'Automatic rollback could not confirm service health; operator action is required.' >&2
    fi
    if [ -f "$config" ] && [ -n "$previous_image" ]; then
      rollback_config=$(mktemp "${config}.rollback.XXXXXX")
      chmod 0600 "$rollback_config"
      python3 - "$config" "$rollback_config" "$previous_image" <<'PYCFG'
import os, sys
source, target, image = sys.argv[1:]
with open(source, encoding="utf-8") as stream:
    lines = stream.readlines()
with open(target, "w", encoding="utf-8") as stream:
    for line in lines:
        stream.write("DIARY_IMAGE=" + image + "\n" if line.startswith("DIARY_IMAGE=") else line)
os.chmod(target, 0o600)
os.replace(target, source)
PYCFG
      chown root:root "$config"
    fi
  fi
  exit "$code"
}
trap restore_previous EXIT

[ "$(id -u)" = 0 ] || die 'Production promotion must run as root on the VM.'
[ -f "$config" ] && [ ! -L "$config" ] || die 'Private hosted-demo config is missing.'
[ "$(stat -c '%u:%a' "$config")" = '0:600' ] || die 'Private hosted-demo config must be root-owned with mode 0600.'
[ -f "$compose" ] || die 'Hosted-demo compose file is missing on the VM.'
registration_token=/srv/diario-hosted-demo/vault/registration.token
privacy_uid=$(id -u diario-hosted-privacy)
set -a
# shellcheck disable=SC1090
source "$config"
set +a
[ "${DIARY_HOSTED_DEMO:-}" = 1 ] || die 'Hosted demo is not enabled in private config.'
for key in DIARY_IMAGE DIARY_HOSTED_ACCESS_USERS CF_ACCESS_TEAM_DOMAIN CF_ACCESS_AUD CLOUDFLARE_TUNNEL_TOKEN; do
  [ -n "${!key:-}" ] || die "Missing hosted-demo setting: $key"
done
previous_image="$DIARY_IMAGE"
[ -n "$previous_image" ] || die 'No previous production image is configured.'
docker container inspect "$service" >/dev/null 2>&1 || die 'Hosted-demo app container is not running.'
docker volume inspect "$volume" >/dev/null 2>&1 || die 'Hosted-demo SQLite volume is missing.'
for file in analysis.token demo-patients.json analytics.sqlite3 literature.sqlite3; do
  [ -s "/srv/diario-hosted-demo/privacy/$file" ] || die 'Hosted-demo privacy data is not initialized.'
done

phase=backup
# Back up every live SQLite store with the existing app image's Python runtime
# and verify each snapshot and a restored copy before changing Compose.
install -d -o root -g root -m 0700 "$backup_root"
backup_stamp=$(date -u +%Y%m%dT%H%M%SZ)
compose_backup="$backup_root/hosted-demo-compose-$backup_stamp.yml"
install -o root -g root -m 0600 "$compose" "$compose_backup"
old_local_image=$(docker inspect --format '{{.Image}}' "$service")
for file in /srv/diario-hosted-demo/privacy/analytics.sqlite3 /srv/diario-hosted-demo/privacy/literature.sqlite3 /srv/diario-hosted-demo/vault/vault.sqlite3; do
  [ -s "$file" ] || die 'A hosted privacy SQLite database is missing.'
done
docker run -i --rm --network none \
  --volume "$volume:/data" \
  --volume /srv/diario-hosted-demo/privacy:/privacy \
  --volume /srv/diario-hosted-demo/vault:/vault \
  --volume "$backup_root:/backup" \
  --env BACKUP_STAMP="$backup_stamp" \
  "$old_local_image" python - <<'PY'
import os, sqlite3
stamp = os.environ["BACKUP_STAMP"]
sources = {
    "auth": "/data/auth.sqlite",
    "analytics": "/privacy/analytics.sqlite3",
    "literature": "/privacy/literature.sqlite3",
    "vault": "/vault/vault.sqlite3",
}
for name, source_path in sources.items():
    target_path = f"/backup/{name}-{stamp}.sqlite3"
    source = sqlite3.connect("file:" + source_path + "?mode=ro", uri=True)
    target = sqlite3.connect(target_path)
    try:
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit(f"{name} SQLite backup integrity check failed")
    finally:
        target.close()
        source.close()
    os.chmod(target_path, 0o600)
    restored_path = target_path + ".restore-check"
    snapshot = sqlite3.connect("file:" + target_path + "?mode=ro", uri=True)
    restored = sqlite3.connect(restored_path)
    try:
        snapshot.backup(restored)
        if restored.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit(f"{name} SQLite restore verification failed")
    finally:
        restored.close()
        snapshot.close()
    os.unlink(restored_path)
PY
chmod 0600 "$backup_root"/auth-"$backup_stamp".sqlite3 "$backup_root"/analytics-"$backup_stamp".sqlite3 "$backup_root"/literature-"$backup_stamp".sqlite3 "$backup_root"/vault-"$backup_stamp".sqlite3
echo 'Auth, analytics, literature, and vault SQLite backups and restore verification passed.'

phase=compose
# Install the workflow's known Compose file so registration.token is mounted
# read-only at the app runtime path. Preserve the prior file for rollback.
compose_tmp=$(mktemp "${compose}.candidate.XXXXXX")
printf '%s' "$PRODUCTION_COMPOSE_B64" | base64 -d > "$compose_tmp"
chmod 0644 "$compose_tmp"
grep -Fq '/srv/diario-hosted-demo/vault/registration.token:/app/data/privacy/registration.token:ro' "$compose_tmp" || die 'Candidate Compose file does not mount the private registration token read-only.'
docker compose --env-file "$config" -f "$compose_tmp" config --quiet >/dev/null
services=$(docker compose --env-file "$config" -f "$compose_tmp" config --services | LC_ALL=C sort)
[ "$services" = $'cloudflared\ndiario-hosted-demo' ] || die 'Candidate Compose file changes the hosted service set.'

phase=retention
# Stage the reviewed retention tool before pulling, but do not let a transfer
# failure leave a partial executable on the VM.
retention_stage=$(mktemp /run/diario-image-retention.XXXXXX)
chmod 0700 "$retention_stage"
printf '%s' "$PRODUCTION_RETENTION_B64" | base64 -d > "$retention_stage"
bash -n "$retention_stage"
printf '%s' "$token" | docker login ghcr.io --username "$user" --password-stdin >/dev/null
unset token

# Reclaim only images outside the current and recorded rollback set before
# pulling, so the rollback image remains available throughout the deployment.
bash "$retention_stage" --apply --candidate "$image" --already-locked --require-space

phase=image
pull_log=$(mktemp)
if ! docker pull "$image" >"$pull_log" 2>&1; then
  if grep -Eqi 'no space left|disk quota|out of space' "$pull_log"; then
    echo 'Image pull failed: VM disk space is insufficient.' >&2
  elif grep -Eqi 'unauthorized|denied|authentication required|requested access' "$pull_log"; then
    echo 'Image pull failed: GHCR authentication or package access was rejected.' >&2
  elif grep -Eqi 'manifest unknown|not found|no matching manifest' "$pull_log"; then
    echo 'Image pull failed: the requested image digest or platform was not found.' >&2
  elif grep -Eqi 'timeout|TLS handshake|i/o timeout|temporary failure|connection refused|network is unreachable' "$pull_log"; then
    echo 'Image pull failed: registry or network connection failed.' >&2
  else
    echo 'Image pull failed: Docker reported an unclassified registry error.' >&2
  fi
  rm -f "$pull_log"
  die 'Image pull did not complete; private registry output was withheld.'
fi
rm -f "$pull_log"
docker logout ghcr.io >/dev/null

phase=compose
# Replace the live Compose file only after retention passed and the candidate
# image pull completed successfully.
install -o root -g root -m 0644 "$compose_tmp" "${compose}.new"
mv "${compose}.new" "$compose"
rm -f "$compose_tmp"
compose_tmp=
compose_replaced=true

phase=privacy
# Extract only the tested privacy server and CLI modules from the immutable
# candidate image. Preserve the VM's current files so a failed candidate can
# restore the original API implementation.
privacy_repo=/opt/diario-hosted-demo/app/privacy
privacy_source_backup="$backup_root/privacy-sources-$backup_stamp"
install -d -o root -g root -m 0700 "$privacy_source_backup"
install -o root -g root -m 0600 "$privacy_repo/server.py" "$privacy_source_backup/server.py"
install -o root -g root -m 0600 "$privacy_repo/__main__.py" "$privacy_source_backup/__main__.py"
candidate_container=$(docker create --entrypoint /bin/true "$image")
candidate_dir=$(mktemp -d)
chmod 0700 "$candidate_dir"
docker cp "$candidate_container:/app/privacy/server.py" "$candidate_dir/server.py" >/dev/null
docker cp "$candidate_container:/app/privacy/__main__.py" "$candidate_dir/__main__.py" >/dev/null
docker rm "$candidate_container" >/dev/null
privacy_sources_replaced=true
install -o root -g root -m 0644 "$candidate_dir/server.py" "$privacy_repo/server.py.new"
install -o root -g root -m 0644 "$candidate_dir/__main__.py" "$privacy_repo/__main__.py.new"
mv "$privacy_repo/server.py.new" "$privacy_repo/server.py"
mv "$privacy_repo/__main__.py.new" "$privacy_repo/__main__.py"
rm -rf "$candidate_dir"
(cd /opt/diario-hosted-demo/app && runuser -u diario-hosted-privacy -- /opt/diario-hosted-demo/venv/bin/python \
  -m privacy --directory /srv/diario-hosted-demo/vault init)
[ "$(stat -c '%u:%a' /srv/diario-hosted-demo/vault/registration.token)" = "$privacy_uid:600" ] || die 'Registration token must be privacy-service-owned with mode 0600.'
systemctl restart diario-hosted-privacy
privacy_ready=false
for _ in $(seq 1 20); do
  if python3 - /srv/diario-hosted-demo/vault/registration.token <<'PY'
import sys, urllib.error, urllib.request
token = open(sys.argv[1], encoding="ascii").read().strip()
request = urllib.request.Request(
    "http://127.0.0.1:8001/v1/identity/patients",
    data=b"{}", headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    method="POST",
)
try:
    urllib.request.urlopen(request, timeout=3)
except urllib.error.HTTPError as error:
    if error.code != 422:
        raise SystemExit(1)
else:
    raise SystemExit(1)
request = urllib.request.Request(
    "http://127.0.0.1:8001/v1/identity/patients/00000000-0000-4000-8000-000000000000",
    headers={"Authorization": "Bearer " + token},
)
try:
    urllib.request.urlopen(request, timeout=3)
except urllib.error.HTTPError as error:
    if error.code != 401:
        raise SystemExit(1)
else:
    raise SystemExit(1)
PY
  then
    privacy_ready=true
    break
  fi
  sleep 2
done
[ "$privacy_ready" = true ] || die 'Privacy registration-only credential probe failed.'
echo 'Privacy service accepts registration token only for patient registration.'



phase=app
# Keep the privacy bind mount and named SQLite volume intact. Compose receives
# the immutable candidate only for this deployment invocation.
candidate_started=true
DIARY_IMAGE="$image" docker compose --env-file "$config" -f "$compose" up -d --no-deps "$service" >/dev/null
healthy=false
for _ in $(seq 1 24); do
  running_image=$(docker inspect --format '{{.Image}}' "$service" 2>/dev/null || true)
  expected_image=$(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null || true)
  if [ -n "$expected_image" ] && [ "$running_image" = "$expected_image" ] &&
     curl --max-time 10 -fsS http://127.0.0.1:3001/api/health >/dev/null; then
    healthy=true
    break
  fi
  sleep 5
done
[ "$healthy" = true ] || die 'Production candidate failed digest or health verification.'

# Ensure future retention runs have the reviewed helper before changing live
# restart configuration.
install -o root -g root -m 0750 "$retention_stage" /usr/local/sbin/diario-image-retention
rm -f "$retention_stage"
retention_stage=

phase=config
# Persist only DIARY_IMAGE in the protected private config for host restarts.
tmp=$(mktemp "${config}.XXXXXX")
chmod 0600 "$tmp"
python3 - "$config" "$tmp" "$image" <<'PY'
import os, sys
source, target, image = sys.argv[1:]
with open(source, encoding="utf-8") as stream:
    lines = stream.readlines()
seen = False
with open(target, "w", encoding="utf-8") as stream:
    for line in lines:
        if line.startswith("DIARY_IMAGE="):
            stream.write("DIARY_IMAGE=" + image + "\n")
            seen = True
        else:
            stream.write(line)
if not seen:
    raise SystemExit("DIARY_IMAGE setting is missing from private config")
os.chmod(target, 0o600)
os.replace(target, source)
PY
chown root:root "$config"
# Keep the last known-good immutable image available for the next retention
# pass. Replace the marker atomically only after health and config persistence.
rollback_tmp=$(mktemp /srv/diario-hosted-demo/rollback-image.XXXXXX)
printf '%s\n' "$previous_image" > "$rollback_tmp"
chown root:root "$rollback_tmp"
chmod 0600 "$rollback_tmp"
mv -f "$rollback_tmp" /srv/diario-hosted-demo/rollback-image
candidate_started=false
echo 'Production image promoted; SQLite volume and private registration token were preserved.'
REMOTE
)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
compose_b64=$(base64 < "$SCRIPT_DIR/hosted-demo-compose.yml" | tr -d '\n')
retention_b64=$(base64 < "$SCRIPT_DIR/azure-image-retention.sh" | tr -d '\n')
run_name="production-${GITHUB_RUN_ID:-manual}-${GITHUB_RUN_ATTEMPT:-1}"
cleanup() {
  az vm run-command delete --resource-group "$RESOURCE_GROUP" --vm-name "$VM_NAME" --name "$run_name" --yes >/dev/null 2>&1 || true
}
trap cleanup EXIT

az vm run-command create \
  --resource-group "$RESOURCE_GROUP" \
  --vm-name "$VM_NAME" \
  --location "$AZURE_LOCATION" \
  --run-command-name "$run_name" \
  --script "$script" \
  --parameters "PRODUCTION_IMAGE=$IMAGE" "PRODUCTION_COMPOSE_B64=$compose_b64" "PRODUCTION_RETENTION_B64=$retention_b64" \
  --protected-parameters "PRODUCTION_GHCR_USER=$GHCR_USER" "PRODUCTION_GHCR_TOKEN=$GHCR_TOKEN" \
  --timeout-in-seconds 900 \
  --output none

result=$(az vm run-command show -g "$RESOURCE_GROUP" --vm-name "$VM_NAME" \
  --run-command-name "$run_name" --expand instanceView --query instanceView.exitCode -o tsv)
if [[ "$result" != 0 ]]; then
  az vm run-command show -g "$RESOURCE_GROUP" --vm-name "$VM_NAME" \
    --run-command-name "$run_name" --expand instanceView --query instanceView.error -o tsv \
    | grep -E '^Production phase failed: (preflight|backup|compose|retention|image|privacy|app|config)$|^Image pull failed: (VM disk space is insufficient|GHCR authentication or package access was rejected|the requested image digest or platform was not found|registry or network connection failed|Docker reported an unclassified registry error)\.$|^At least 8 GiB free Docker data space is required\.$' || true
  echo "Production promotion failed with remote exit code ${result:-unknown}." >&2
  exit 1
fi
