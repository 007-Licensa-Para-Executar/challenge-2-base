#!/usr/bin/env bash
set -euo pipefail
set +x

APP_REPO=ghcr.io/007-licensa-para-executar/challenge-2-base
MIN_FREE_KIB=8388608

usage() {
  cat <<'EOF'
Usage: azure-image-retention.sh [--apply] [--candidate IMAGE_REF] [--already-locked] [--require-space]

Default mode reports usage without deleting anything. --apply removes unused
images from the hosted application repository. --candidate protects a promotion
image; --already-locked means the caller holds the production lock.
--require-space checks for 8 GiB free after cleanup.
EOF
}
die() { echo "$*" >&2; exit 1; }

apply=false
already_locked=false
require_space=false
candidate=
while (($#)); do
  case "$1" in
    --apply) apply=true ;;
    --candidate) (($# >= 2)) || die '--candidate requires an image reference'; candidate=$2; shift ;;
    --already-locked) already_locked=true ;;
    --require-space) require_space=true ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "Unknown argument: $1" ;;
  esac
  shift
done

config=${DIARY_HOSTED_DEMO_CONFIG:-/etc/diario-hosted-demo.env}
rollback_file=${DIARY_ROLLBACK_IMAGE_FILE:-/srv/diario-hosted-demo/rollback-image}
lock_file=${DIARY_PRODUCTION_LOCK_FILE:-/run/lock/diario-hosted-demo-production.lock}
[[ -f "$config" && ! -L "$config" && -r "$config" ]] || die "Hosted demo config is missing or unsafe: $config"
# Read just DIARY_IMAGE; never execute shell content from the config.
configured=$(python3 - "$config" <<'PY'
import re, sys
value = None
for line in open(sys.argv[1], encoding="utf-8"):
    match = re.match(r"^\s*DIARY_IMAGE\s*=\s*(.*?)\s*(?:#.*)?$", line)
    if match:
        raw = match.group(1).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1]
        value = raw
if value:
    print(value)
PY
)
[[ -n "$configured" ]] || die 'DIARY_IMAGE is missing from hosted demo config.'
previous=
if [[ -f "$rollback_file" && ! -L "$rollback_file" ]]; then IFS= read -r previous < "$rollback_file" || true; fi

if ! $already_locked; then
  exec 9>"$lock_file"
  if ! flock -n 9; then echo 'Another hosted production operation is running; retention skipped.'; exit 0; fi
fi

# Any failed inventory command must stop before the first mutation.
protected=()
for ref in "$configured" "$previous" "$candidate"; do
  [[ -n "$ref" ]] || continue
  protected+=("$ref")
  if [[ "$ref" == "$candidate" ]]; then
    id=$(docker image inspect --format '{{.Id}}' "$ref" 2>/dev/null || true)
  else
    id=$(docker image inspect --format '{{.Id}}' "$ref") || die "Could not inspect protected image reference: $ref"
  fi
  [[ -n "$id" ]] || { [[ "$ref" == "$candidate" ]] && continue; die "Protected image reference has no canonical ID: $ref"; }
  protected+=("$id")
done

container_output=$(docker ps -aq --no-trunc) || die 'Could not list containers; refusing cleanup.'
container_ids=()
while IFS= read -r cid; do [[ -n "$cid" ]] && container_ids+=("$cid"); done <<< "$container_output"
for cid in "${container_ids[@]}"; do
  id=$(docker inspect --format '{{.Image}}' "$cid") || die "Could not inspect container $cid; refusing cleanup."
  [[ -n "$id" ]] || die "Container $cid has no image ID; refusing cleanup."
  protected+=("$id")
done

# --digests exposes digest-only repository references. Include every local tag
# and digest, then classify canonical IDs that have any foreign repository ref.
image_output=$(docker image ls --digests --no-trunc --format '{{.Repository}} {{.Tag}} {{.Digest}} {{.ID}}') || die 'Could not list images; refusing cleanup.'
images=()
while IFS= read -r entry; do [[ -n "$entry" ]] && images+=("$entry"); done <<< "$image_output"

is_protected() {
  local needle=$1 item
  for item in "${protected[@]}"; do [[ "$needle" == "$item" ]] && return 0; done
  return 1
}
has_foreign_repo() {
  local target=$1 line repo tag digest id
  for line in "${images[@]}"; do
    read -r repo tag digest id <<< "$line"
    [[ "$id" == "$target" && "$repo" != "$APP_REPO" ]] && return 0
  done
  return 1
}

selected_ids=()
[[ ${#selected_ids[@]} -ge 0 ]]
for entry in "${images[@]}"; do
  read -r repo tag digest id <<< "$entry"
  [[ -n "$repo" && -n "$id" && "$repo" == "$APP_REPO" ]] || continue
  ref=
  [[ "$tag" != '<none>' ]] && ref="$repo:$tag"
  [[ "$digest" != '<none>' ]] && { [[ -n "$ref" ]] && ref+=" "; ref+="$repo@$digest"; }
  if is_protected "$id" || { [[ -n "$ref" ]] && is_protected "$ref"; }; then
    echo "KEEP $repo:$tag $digest ($id) protected"
  elif has_foreign_repo "$id"; then
    echo "KEEP $repo:$tag $digest ($id) also tagged in a foreign repository"
  else
    echo "REMOVE $repo:$tag $digest ($id) unused"
    found=false
    for existing in "${selected_ids[@]}"; do [[ "$existing" == "$id" ]] && found=true; done
    $found || selected_ids+=("$id")
  fi
done

before_kib=$(df -Pk / | awk 'NR==2 {print $4}')
[[ "$before_kib" =~ ^[0-9]+$ ]] || die 'Could not determine free host-root space.'
echo "Host root filesystem before cleanup: $((before_kib / 1024 / 1024)) GiB free."
paths=(/var/lib/containerd)
[[ -e /var/lib/docker ]] && paths+=(/var/lib/docker)
for path in "${paths[@]}"; do
  blocks=$(df -Pk "$path" | awk 'NR==2 {print $4}')
  [[ "$blocks" =~ ^[0-9]+$ ]] || die "Could not determine free space for $path."
  echo "$path filesystem before cleanup: $((blocks / 1024 / 1024)) GiB free."
done

if $apply; then
  # Remove all app-owned tags/digests first. A mixed-repository image was
  # excluded above. Remove the canonical ID only after checking Docker's live
  # inventory, which also avoids a second rm for an already-untagged image.
  for id in "${selected_ids[@]-}"; do
    [[ -n "$id" ]] || continue
    ref_count=0
    for entry in "${images[@]}"; do
      read -r repo tag digest image_id <<< "$entry"
      [[ "$repo" == "$APP_REPO" && "$image_id" == "$id" ]] || continue
      [[ "$tag" == '<none>' ]] || ((ref_count+=1))
      [[ "$digest" == '<none>' ]] || ((ref_count+=1))
    done
    if ((ref_count <= 1)); then
      docker image rm "$id"
    else
      for entry in "${images[@]}"; do
        read -r repo tag digest image_id <<< "$entry"
        [[ "$repo" == "$APP_REPO" && "$image_id" == "$id" ]] || continue
        for ref in "$repo:$tag" "$repo@$digest"; do
          [[ "$ref" != *'<none>' ]] || continue
          ref_id=$(docker image inspect --format '{{.Id}}' "$ref" 2>/dev/null) || continue
          [[ "$ref_id" == "$id" ]] || die "Image reference changed during retention: $ref"
          docker image rm "$ref"
        done
      done
    fi
    remaining=$(docker image ls --digests --no-trunc --format '{{.Repository}} {{.Tag}} {{.Digest}} {{.ID}}') || die 'Could not verify image removal.'
    if awk -v id="$id" '$4 == id {found=1} END {exit !found}' <<< "$remaining"; then
      docker image rm "$id"
    fi
  done
fi

for path in / /var/lib/containerd "${paths[@]:1}"; do
  [[ -e "$path" || "$path" == / ]] || continue
  blocks=$(df -Pk "$path" | awk 'NR==2 {print $4}')
  [[ "$blocks" =~ ^[0-9]+$ ]] || die "Could not determine free space for $path."
  echo "$path filesystem after cleanup: $((blocks / 1024 / 1024)) GiB free."
  if $require_space; then ((blocks >= MIN_FREE_KIB)) || die "At least 8 GiB free is required on $path after image cleanup."; fi
done
if $apply; then echo 'Image retention applied.'; else echo 'Dry run only; pass --apply to remove listed images.'; fi
