#!/usr/bin/env bash
set -euo pipefail
set +x
: "${RESOURCE_GROUP:?Set RESOURCE_GROUP}"
: "${VM_NAME:?Set VM_NAME}"
script=$(cat <<'REMOTE'
#!/usr/bin/env bash
set -euo pipefail
set +x
for attempt in $(seq 1 6); do
  if curl --fail --silent http://127.0.0.1:3000/api/health >/dev/null &&
    curl --fail --silent http://127.0.0.1:3000/psicologa >/dev/null; then
    echo 'staging health and dashboard passed'
    exit 0
  fi
  sleep 5
done
echo 'staging health check failed' >&2
exit 1
REMOTE
)
run_name="smoke-${GITHUB_RUN_ID:-manual}-${GITHUB_RUN_ATTEMPT:-1}"
trap 'az vm run-command delete --resource-group "$RESOURCE_GROUP" --vm-name "$VM_NAME" --name "$run_name" --yes >/dev/null 2>&1 || true' EXIT
az vm run-command create \
  --resource-group "$RESOURCE_GROUP" \
  --vm-name "$VM_NAME" \
  --location "${AZURE_LOCATION:?Set AZURE_LOCATION}" \
  --run-command-name "$run_name" \
  --script "$script" \
  --timeout-in-seconds 120 \
  --output none

[[ "$(az vm run-command show -g "$RESOURCE_GROUP" --vm-name "$VM_NAME" --run-command-name "$run_name" --expand instanceView --query instanceView.exitCode -o tsv)" == 0 ]]
