#!/usr/bin/env bash
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/run/lock" "$tmp/srv"
cat >"$tmp/bin/flock" <<'EOF'
#!/usr/bin/env bash
[[ "${FAKE_LOCK_BUSY:-0}" == 1 ]] && exit 1
exit 0
EOF
cat >"$tmp/bin/df" <<'EOF'
#!/usr/bin/env bash
path=${@: -1}
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n'
if [[ "${FAKE_LOW_SPACE:-0}" == 1 && ( "$path" == /var/lib/containerd || "$path" == / ) ]]; then
  printf '/dev/fake 20000000 1 1000 1%% /fake\n'
else
  printf '/dev/fake 20000000 1 9000000 1%% /fake\n'
fi
EOF
cat >"$tmp/config" <<'EOF'
DIARY_IMAGE='ghcr.io/007-licensa-para-executar/challenge-2-base@sha256:current'
EOF
printf '%s\n' 'ghcr.io/007-licensa-para-executar/challenge-2-base@sha256:healthy' > "$tmp/srv/rollback-image"
cat >"$tmp/state" <<'EOF'
ghcr.io/007-licensa-para-executar/challenge-2-base current <none> sha256:currentid
ghcr.io/007-licensa-para-executar/challenge-2-base stable <none> sha256:sharedid
ghcr.io/other/project shared <none> sha256:sharedid
ghcr.io/007-licensa-para-executar/challenge-2-base <none> sha256:orphan sha256:orphanid
ghcr.io/007-licensa-para-executar/challenge-2-base obsolete <none> sha256:oldid
EOF
cat >"$tmp/bin/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
state=${FAKE_STATE:?}
case "$1 $2" in
  'image inspect')
    case "$5" in
      ghcr.io/007-licensa-para-executar/challenge-2-base@sha256:current) echo sha256:currentid ;;
      ghcr.io/007-licensa-para-executar/challenge-2-base@sha256:healthy) echo sha256:healthyid ;;
      ghcr.io/007-licensa-para-executar/challenge-2-base:candidate) echo sha256:candidateid ;;
      *) exit 1 ;;
    esac ;;
  'ps -aq') echo container-stopped-canonical-1234567890 ;;
  'inspect --format') [[ "$3" == '{{.Image}}' ]] && echo sha256:oldid ;;
  'image ls') awk 'BEGIN{OFS=" "} {print $1,$2,$3,$5}' "$state" ;;
  'image rm')
    target=$3
    awk -v ref="$target" -v id="$target" '$1 ":" $2 != ref && $1 "@" $4 != ref && $5 != id' "$state" > "$state.new"
    mv "$state.new" "$state"
    echo "removed $target" ;;
  *) echo "unexpected docker args: $*" >&2; exit 2 ;;
esac
EOF
chmod +x "$tmp/bin/docker" "$tmp/bin/flock" "$tmp/bin/df"
export PATH="$tmp/bin:$PATH" FAKE_STATE="$tmp/state"
export DIARY_HOSTED_DEMO_CONFIG="$tmp/config"
export DIARY_ROLLBACK_IMAGE_FILE="$tmp/srv/rollback-image"
export DIARY_PRODUCTION_LOCK_FILE="$tmp/run/lock/production.lock"

script="$(cd "$(dirname "$0")" && pwd)/azure-image-retention.sh"
dry=$($script --candidate ghcr.io/007-licensa-para-executar/challenge-2-base:candidate)
[[ "$dry" == *'Dry run only'* ]]
grep -q 'obsolete' "$tmp/state"

space_output=$($script --apply --candidate ghcr.io/007-licensa-para-executar/challenge-2-base:candidate --require-space)
! grep -q 'obsolete' "$tmp/state"
grep -q 'shared' "$tmp/state"
grep -q 'current' "$tmp/state"
[[ "$space_output" == *'after cleanup'* ]]

export FAKE_LOW_SPACE=1
if $script --apply --already-locked --require-space >/dev/null 2>&1; then
  echo 'expected post-cleanup low-space failure' >&2; exit 1
fi
unset FAKE_LOW_SPACE
export FAKE_LOCK_BUSY=1
skip_output=$($script --apply)
[[ "$skip_output" == *'retention skipped'* ]]
echo 'azure-image-retention fake-Docker checks passed.'
