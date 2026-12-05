#!/bin/sh
# Logical backup of the NEXORA PostgreSQL database (compose deployment).
#
#   backup.sh [--dir DIR] [--keep N]
#
#   --dir DIR   backup directory (default $NEXORA_BACKUP_DIR or /var/backups/nexora)
#   --keep N    after a successful backup keep only the N newest dumps (default: keep all)
#
# What it does: runs `pg_dump --format=custom` INSIDE the postgres container (the database
# password is read from the container's own environment, never from a command line), writes a
# timestamped file with mode 0600 plus a .sha256 checksum, and verifies that pg_restore can read
# the dump before declaring success. It never overwrites an existing dump. The path of the new
# dump is the last line on stdout; all messages go to stderr.
#
# Exit codes: 0 ok, 1 backup failed, 64 usage, 66 env file missing, 73 refused to overwrite.
set -eu

. "$(dirname -- "$0")/lib.sh"

dir=$BACKUP_DIR_DEFAULT
keep=''

while [ $# -gt 0 ]; do
  case $1 in
    --dir)
      [ $# -ge 2 ] || die 64 "--dir needs a value"
      dir=$2
      shift 2
      ;;
    --keep)
      [ $# -ge 2 ] || die 64 "--keep needs a value"
      keep=$2
      shift 2
      ;;
    -h | --help)
      sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die 64 "unknown argument '$1' (see --help)" ;;
  esac
done

case $keep in
  '' | *[!0-9]*) [ -z "$keep" ] || die 64 "--keep must be a positive integer" ;;
  *) [ "$keep" -ge 1 ] || die 64 "--keep must be a positive integer" ;;
esac

require_env_file
umask 077
mkdir -p -- "$dir"

final="$dir/nexora-$(utc_stamp).dump"
partial="$final.partial"
if [ -e "$final" ] || [ -e "$partial" ]; then
  die 73 "'$final' already exists; refusing to overwrite (wait a second and retry)"
fi

cleanup() {
  rm -f -- "$partial"
}
trap cleanup EXIT INT TERM

log "dumping database to $final"
# noclobber: creating the file must not replace anything
(
  set -C
  : >"$partial"
)
# shellcheck disable=SC2016  # the variables must expand INSIDE the container, not on the host
if ! dc exec -T postgres sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" exec pg_dump --format=custom --no-owner -U "$POSTGRES_USER" "$POSTGRES_DB"' \
  >"$partial"; then
  die 1 "pg_dump failed (is the postgres service running?)"
fi
[ -s "$partial" ] || die 1 "pg_dump produced an empty file"

if ! verify_dump_readable "$partial"; then
  die 1 "the dump is not readable by pg_restore; NOT keeping it"
fi

mv -- "$partial" "$final"
chmod 600 "$final"
printf '%s  %s\n' "$(sha256_of "$final")" "$(basename -- "$final")" >"$final.sha256"
chmod 600 "$final.sha256"
trap - EXIT INT TERM
log "backup verified: $(basename -- "$final") ($(wc -c <"$final" | tr -d ' ') bytes)"

if [ -n "$keep" ]; then
  find "$dir" -maxdepth 1 -type f -name 'nexora-*.dump' | sort -r | awk -v k="$keep" 'NR > k' |
    while IFS= read -r old; do
      log "retention: removing $(basename -- "$old")"
      rm -f -- "$old" "$old.sha256"
    done
fi

printf '%s\n' "$final"
