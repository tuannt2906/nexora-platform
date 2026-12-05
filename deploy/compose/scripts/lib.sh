#!/bin/sh
# Shared helpers for the NEXORA compose operations scripts (sourced, never executed).
#
# Configuration (environment variables, all optional):
#   NEXORA_ENV_FILE          env file with the deployment settings and secrets
#                            (default /etc/nexora/nexora.env; keep it OUTSIDE the repository)
#   NEXORA_COMPOSE_DIR       directory holding docker-compose.yml (default: parent of scripts/)
#   NEXORA_COMPOSE_OVERRIDE  extra compose file, e.g. docker-compose.dev.yml (build from source)
#   NEXORA_BACKUP_DIR        where dumps live (default /var/backups/nexora)

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
COMPOSE_DIR=${NEXORA_COMPOSE_DIR:-$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)}
ENV_FILE=${NEXORA_ENV_FILE:-/etc/nexora/nexora.env}
# shellcheck disable=SC2034  # used by the scripts that source this file
BACKUP_DIR_DEFAULT=${NEXORA_BACKUP_DIR:-/var/backups/nexora}
PROG=$(basename -- "$0")

log() {
  printf '[%s] %s\n' "$PROG" "$*" >&2
}

die() {
  status=$1
  shift
  printf '[%s] ERROR: %s\n' "$PROG" "$*" >&2
  exit "$status"
}

require_env_file() {
  [ -r "$ENV_FILE" ] || die 66 "env file '$ENV_FILE' is not readable (set NEXORA_ENV_FILE)"
}

# docker compose bound to this deployment. Secrets are read by compose from the env file; they
# never appear on any command line.
dc() {
  if [ -n "${NEXORA_COMPOSE_OVERRIDE:-}" ]; then
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_DIR/docker-compose.yml" \
      -f "$NEXORA_COMPOSE_OVERRIDE" "$@"
  else
    docker compose --env-file "$ENV_FILE" -f "$COMPOSE_DIR/docker-compose.yml" "$@"
  fi
}

utc_stamp() {
  date -u +%Y%m%dT%H%M%SZ
}

# Prints only the hex digest of a file.
sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -- "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 -- "$1" | awk '{print $1}'
  else
    die 69 "neither sha256sum nor shasum is installed"
  fi
}

# Succeeds when "<file>.sha256" exists and matches the file.
verify_checksum() {
  sidecar="$1.sha256"
  [ -f "$sidecar" ] || return 2
  expected=$(awk 'NR==1 {print $1}' "$sidecar")
  actual=$(sha256_of "$1")
  [ -n "$expected" ] && [ "$expected" = "$actual" ]
}

# Integrity check of a custom-format dump: pg_restore must be able to read its table of contents.
# Runs inside the postgres container (which must be running) so no client tools are needed on the host.
verify_dump_readable() {
  dc exec -T postgres pg_restore --list <"$1" >/dev/null 2>&1
}
