#!/bin/sh
# Restore the NEXORA PostgreSQL database from a dump made by backup.sh (compose deployment).
#
#   restore.sh --yes [--no-start] DUMP_FILE
#
# THIS REPLACES THE CURRENT DATABASE CONTENT. It refuses to run without --yes.
#
# Order of operations (it stops at the first problem, before touching anything, until step 4):
#   1. the dump must exist, have a .sha256 file next to it, and match it
#   2. postgres is started if needed and pg_restore must be able to read the dump
#   3. the web and control-plane services are stopped
#   4. pg_restore --clean --if-exists --no-owner --single-transaction (all or nothing)
#   5. migrations are run (`docker compose run --rm migrate`) so an older dump reaches the
#      schema of the image tag in the env file
#   6. the whole stack is started and waited for (skipped with --no-start)
#
# Exit codes: 0 ok, 1 restore failed, 64 usage / missing --yes, 65 dump rejected (missing or bad
# checksum, unreadable), 66 env file missing.
set -eu

. "$(dirname -- "$0")/lib.sh"

confirmed=no
start=yes
dump=''

while [ $# -gt 0 ]; do
  case $1 in
    --yes)
      confirmed=yes
      shift
      ;;
    --no-start)
      start=no
      shift
      ;;
    -h | --help)
      sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    -*) die 64 "unknown argument '$1' (see --help)" ;;
    *)
      [ -z "$dump" ] || die 64 "only one dump file may be given"
      dump=$1
      shift
      ;;
  esac
done

[ -n "$dump" ] || die 64 "usage: restore.sh --yes [--no-start] DUMP_FILE"
[ "$confirmed" = yes ] || die 64 "refusing to replace the database without --yes"
[ -f "$dump" ] || die 65 "dump '$dump' does not exist"
[ -f "$dump.sha256" ] || die 65 "no checksum file '$dump.sha256': refusing an unverified dump"
require_env_file

if ! verify_checksum "$dump"; then
  die 65 "checksum mismatch for '$dump': the file is corrupt or was modified"
fi
log "checksum ok"

log "starting postgres"
dc up -d --wait postgres || die 1 "postgres did not become healthy"
if ! verify_dump_readable "$dump"; then
  die 65 "pg_restore cannot read '$dump'"
fi
log "dump is readable"

log "stopping web and control-plane"
dc stop web control-plane || die 1 "could not stop the application services"

log "restoring (single transaction: on failure the database is left unchanged)"
# shellcheck disable=SC2016  # the variables must expand INSIDE the container, not on the host
if ! dc exec -T postgres sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" exec pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  <"$dump"; then
  die 1 "pg_restore failed; the database was NOT modified. Application services are stopped: fix the cause, then re-run or start them with 'docker compose up -d'"
fi

log "running migrations"
dc run --rm migrate || die 1 "migrations failed after the restore; application services stay stopped"

if [ "$start" = yes ]; then
  log "starting the stack"
  dc up -d --wait --remove-orphans || die 1 "the stack did not become healthy after the restore"
fi
log "restore complete from $(basename -- "$dump")"
