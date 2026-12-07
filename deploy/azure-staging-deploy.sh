#!/usr/bin/env bash
set -euo pipefail
set +x

: "${RESOURCE_GROUP:?Set RESOURCE_GROUP}"
: "${VM_NAME:?Set VM_NAME}"
: "${IMAGE:?Set IMAGE}"
: "${GHCR_TOKEN:?Set GHCR_TOKEN}"
: "${GHCR_USER:?Set GHCR_USER}"

script=$(cat <<'REMOTE'
#!/usr/bin/env bash
set -euo pipefail
set +x
image="$STAGING_IMAGE"
user="$STAGING_GHCR_USER"
token="$STAGING_GHCR_TOKEN"
unset STAGING_GHCR_TOKEN
name=diario-staging
previous=diario-staging-previous
candidate_started=false
DOCKER_CONFIG=$(mktemp -d)
export DOCKER_CONFIG

restore() {
  code=$?
  docker logout ghcr.io >/dev/null 2>&1 || true
  rmdir "$DOCKER_CONFIG" 2>/dev/null || true
  if [ "$code" -ne 0 ]; then
    if [ "$candidate_started" = true ]; then
      docker rm -f "$name" >/dev/null 2>&1 || true
    fi
    if docker container inspect "$previous" >/dev/null 2>&1; then
      docker rename "$previous" "$name"
      docker start "$name" >/dev/null
      echo 'Previous staging container restored.'
    fi
  fi
  exit "$code"
}
trap restore EXIT
printf '%s' "$token" | docker login ghcr.io --username "$user" --password-stdin >/dev/null
docker pull "$image"
docker logout ghcr.io >/dev/null

if docker container inspect "$name" >/dev/null 2>&1; then
  docker stop "$name" >/dev/null
  docker rename "$name" "$previous"
fi
candidate_started=true
docker run -d --restart unless-stopped --name "$name" --network host \
  --volume diario_staging_sqlite:/data \
  --env HOSTNAME=127.0.0.1 --env ENABLE_OLLAMA_EMOTION=false \
  --env REQUIRE_PSICOLOGA_AUTH=false "$image" >/dev/null

for _ in $(seq 1 24); do
  if curl --max-time 5 -fsS http://127.0.0.1:3000/api/health >/dev/null &&
     curl --max-time 5 -fsS http://127.0.0.1:3000/psicologa >/dev/null; then
    docker rm "$previous" >/dev/null 2>&1 || true
    echo 'Staging health and dashboard passed.'
    exit 0
  fi
  sleep 5
done
echo 'Staging smoke failed.' >&2
exit 1
REMOTE
)

run_name="deploy-${GITHUB_RUN_ID:-manual}-${GITHUB_RUN_ATTEMPT:-1}"
cleanup() {
  az vm run-command delete --resource-group "$RESOURCE_GROUP" --vm-name "$VM_NAME" --name "$run_name" --yes >/dev/null 2>&1 || true
}
trap cleanup EXIT

az vm run-command create \
  --resource-group "$RESOURCE_GROUP" \
  --vm-name "$VM_NAME" \
  --location "${AZURE_LOCATION:?Set AZURE_LOCATION}" \
  --run-command-name "$run_name" \
  --script "$script" \
  --parameters "STAGING_IMAGE=$IMAGE" \
  --protected-parameters "STAGING_GHCR_USER=$GHCR_USER" "STAGING_GHCR_TOKEN=$GHCR_TOKEN" \
  --timeout-in-seconds 900 \
  --output none

[[ "$(az vm run-command show -g "$RESOURCE_GROUP" --vm-name "$VM_NAME" --run-command-name "$run_name" --expand instanceView --query instanceView.exitCode -o tsv)" == 0 ]]
