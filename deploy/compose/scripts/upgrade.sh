#!/bin/sh
# Upgrade (or roll back) the NEXORA compose deployment to an immutable image tag.
#
#   upgrade.sh [--no-backup] [--backup-dir DIR] IMAGE_TAG
#
# IMAGE_TAG is the tag of an already published release (the full git SHA, or a version such as
# 1.2.3). Floating tags (latest, stable, main, ...) are refused.
#
# Steps:
#   1. validate the tag and read the current NEXORA_IMAGE_TAG from the env file
#   2. back up the database with backup.sh (skipped by --no-backup); a failed backup aborts the
#      upgrade before anything has changed
#   3. switch NEXORA_IMAGE_TAG in the env file (a copy is kept as <env>.bak-<timestamp>; the file
#      is replaced atomically, never edited in place)
#   4. pull the images (skipped when NEXORA_SKIP_PULL=1: local/CI images), run the migrations
#      (`docker compose run --rm migrate`), `up -d --wait`, then the smoke test
#   5. if ANY step of 4 fails the previous tag is restored automatically (re-up) and the script
#      exits non-zero. Schema migrations are expand-only, so the previous application version
#      runs on the migrated schema; restoring the database is only needed for data damage.
#
# Smoke test credentials: NEXORA_SMOKE_TOKEN (an operator/admin service token) from the env file
# or the environment, otherwise the bootstrap administrator login. After you rotated the
# bootstrap password, create a service token and put it into the env file as NEXORA_SMOKE_TOKEN.
#
# Other variables: NEXORA_ENV_FILE, NEXORA_COMPOSE_DIR, NEXORA_COMPOSE_OVERRIDE (see lib.sh),
# NEXORA_SMOKE_BASE_URL (default http://127.0.0.1:$NEXORA_WEB_PORT), NEXORA_SMOKE_SCRIPT,
# PYTHON (default python3).
#
# Exit codes: 0 upgraded, 1 failed and rolled back (or backup failed, nothing changed),
# 2 failed AND the rollback failed (manual action required), 64 usage, 66 env file missing.
set -eu

. "$(dirname -- "$0")/lib.sh"

backup=yes
backup_dir=$BACKUP_DIR_DEFAULT
tag=''

while [ $# -gt 0 ]; do
  case $1 in
    --no-backup)
      backup=no
      shift
      ;;
    --backup-dir)
      [ $# -ge 2 ] || die 64 "--backup-dir needs a value"
      backup_dir=$2
      shift 2
      ;;
    -h | --help)
      sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    -*) die 64 "unknown argument '$1' (see --help)" ;;
    *)
      [ -z "$tag" ] || die 64 "only one image tag may be given"
      tag=$1
      shift
      ;;
  esac
done

[ -n "$tag" ] || die 64 "usage: upgrade.sh [--no-backup] [--backup-dir DIR] IMAGE_TAG"

valid_tag() {
  case $1 in
    latest | stable | lts | main | master | edge | nightly | current | dev | '') return 1 ;;
    *[!A-Za-z0-9._-]*) return 1 ;;
    [!A-Za-z0-9]*) return 1 ;;
  esac
  [ "${#1}" -le 128 ]
}
valid_tag "$tag" || die 64 "'$tag' is not an acceptable immutable image tag (floating tags are refused)"

require_env_file
previous=$(sed -n 's/^NEXORA_IMAGE_TAG=//p' "$ENV_FILE" | tail -n 1)
[ -n "$previous" ] || die 66 "NEXORA_IMAGE_TAG is not set in '$ENV_FILE'"
if [ "$previous" = "$tag" ]; then
  log "already running tag $tag; nothing to do"
  exit 0
fi

# Atomically set NEXORA_IMAGE_TAG: temp file in the same directory, then rename.
set_env_tag() {
  env_dir=$(dirname -- "$ENV_FILE")
  tmp=$(mktemp "$env_dir/.nexora-env.XXXXXX") || return 1
  chmod 600 "$tmp"
  if grep -q '^NEXORA_IMAGE_TAG=' "$ENV_FILE"; then
    sed "s|^NEXORA_IMAGE_TAG=.*|NEXORA_IMAGE_TAG=$1|" "$ENV_FILE" >"$tmp" || {
      rm -f -- "$tmp"
      return 1
    }
  else
    {
      cat -- "$ENV_FILE"
      printf 'NEXORA_IMAGE_TAG=%s\n' "$1"
    } >"$tmp" || {
      rm -f -- "$tmp"
      return 1
    }
  fi
  mv -- "$tmp" "$ENV_FILE"
}

run_smoke() {
  smoke_script=${NEXORA_SMOKE_SCRIPT:-$COMPOSE_DIR/../../tests/smoke/smoke.py}
  python=${PYTHON:-python3}
  (
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
    base=${NEXORA_SMOKE_BASE_URL:-http://127.0.0.1:${NEXORA_WEB_PORT:-8080}}
    if [ -n "${NEXORA_SMOKE_TOKEN:-}" ]; then
      exec "$python" "$smoke_script" --base-url "$base" --token-env NEXORA_SMOKE_TOKEN \
        --wait-seconds 90
    fi
    exec "$python" "$smoke_script" --base-url "$base" \
      --username "${NEXORA_BOOTSTRAP_ADMIN_USERNAME:-admin}" \
      --password-env NEXORA_BOOTSTRAP_ADMIN_PASSWORD --wait-seconds 90
  )
}

apply_current_tag() {
  if [ "${NEXORA_SKIP_PULL:-0}" != 1 ]; then
    log "pulling images"
    dc pull || return 1
  fi
  log "running migrations"
  dc run --rm migrate || return 1
  log "starting the stack"
  dc up -d --wait --remove-orphans || return 1
  log "running the smoke test"
  run_smoke || return 1
}

if [ "$backup" = yes ]; then
  log "backing up the database first"
  if ! sh "$SCRIPT_DIR/backup.sh" --dir "$backup_dir" >/dev/null; then
    die 1 "backup failed: upgrade aborted, nothing was changed (use --no-backup to skip the backup)"
  fi
fi

stamp=$(utc_stamp)
env_backup="$ENV_FILE.bak-$stamp"
(
  umask 077
  set -C
  cat -- "$ENV_FILE" >"$env_backup"
) || die 1 "could not save a copy of the env file to '$env_backup'"
log "env file copy: $env_backup"

log "switching NEXORA_IMAGE_TAG: $previous -> $tag"
set_env_tag "$tag" || die 1 "could not update '$ENV_FILE' (unchanged)"

if apply_current_tag; then
  log "upgrade to $tag succeeded (previous tag: $previous, env copy: $env_backup)"
  exit 0
fi

log "UPGRADE FAILED: rolling back to $previous"
if ! set_env_tag "$previous"; then
  die 2 "ROLLBACK FAILED: could not restore the tag; restore '$env_backup' manually"
fi
if dc up -d --wait --remove-orphans && run_smoke; then
  die 1 "upgrade to $tag FAILED and was ROLLED BACK to $previous (the stack is healthy on $previous)"
fi
die 2 "upgrade to $tag FAILED and the ROLLBACK to $previous FAILED: manual action required (env copy: $env_backup, database backup in $backup_dir)"
