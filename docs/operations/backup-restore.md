# Backup and restore (PostgreSQL)

Scope: the Control Plane database: connection registry, users, token hashes, catalog, jobs, audit
log and migration state. It is the only stateful component in this milestone. Backups are
**logical dumps** (`pg_dump --format=custom`).

For Docker Compose servers the procedure is implemented by two scripts that are unit-tested with a
fake `docker` in CI and exercised end-to-end (backup, destroy, restore, verify through the API) by
the *Stack smoke test* workflow:

| Script | Purpose |
|---|---|
| `deploy/compose/scripts/backup.sh` | verified, checksummed dump |
| `deploy/compose/scripts/restore.sh` | verified restore + migrations + restart |

> Status: the scripts and the CI drill exist. A restore drill on **your** server has not been done
> until you do it and record it (checklist at the bottom).

## What is and is NOT guaranteed

| | |
|---|---|
| RPO | the age of your newest verified dump. With the daily timer below, up to ~24 h of changes can be lost. Nothing is replicated or streamed |
| RTO | not guaranteed: it is the time you need to restore on your hardware (measure it in the drill) |
| Consistency | each dump is a consistent snapshot (`pg_dump` uses one transaction) |
| Integrity | a dump is only kept if `pg_restore --list` can read it; restore refuses a file whose `.sha256` is missing or does not match |
| Not covered | point-in-time recovery, WAL archiving, multi-node HA, off-site copies (below), the `postgres-data` volume itself, your env file / secret manager (back those up separately) |

Dumps contain password **hashes**, token **hashes** and the audit log: store them with the same
care as production secrets (the scripts create them with mode `0600`; encrypt before copying away).

Fill these in for your environment and review them quarterly:

| Objective | Value |
|-----------|-------|
| RPO | e.g. 24 h |
| RTO | e.g. 1 h |
| Retention | e.g. 14 daily dumps locally + weekly/monthly off-site |

## 1. Take a backup (Docker Compose)

```bash
export NEXORA_ENV_FILE=/etc/nexora/nexora.env          # default
export NEXORA_BACKUP_DIR=/var/backups/nexora           # default
/opt/nexora/deploy/compose/scripts/backup.sh [--dir DIR] [--keep N]
```

What it does, in order:

1. creates the directory (mode `0700` via `umask 077`) and refuses to overwrite an existing dump;
2. runs `pg_dump --format=custom --no-owner` **inside the postgres container** through
   `docker compose exec -T postgres` - the database password is read from the container's own
   environment, it never appears on a command line or in `ps`;
3. fails on an empty file, then verifies the file with `pg_restore --list`; a dump that fails is
   deleted, never kept;
4. renames it to `nexora-<UTC timestamp>.dump` (mode `0600`) and writes `nexora-<UTC timestamp>.dump.sha256`;
5. with `--keep N` deletes all but the N newest `nexora-*.dump` (and their `.sha256`);
6. prints the dump path as the **last line on stdout** (messages go to stderr).

Exit codes: `0` ok, `1` backup failed (nothing kept), `64` usage, `66` env file missing,
`73` target already exists.

If you build from source with the dev override, export
`NEXORA_COMPOSE_OVERRIDE=/opt/nexora/deploy/compose/docker-compose.dev.yml` for all scripts.

### Schedule it

systemd (preferred; `Persistent=true` catches up after downtime):

```ini
# /etc/systemd/system/nexora-backup.service
[Unit]
Description=NEXORA database backup
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
Environment=NEXORA_ENV_FILE=/etc/nexora/nexora.env
Environment=NEXORA_BACKUP_DIR=/var/backups/nexora
ExecStart=/bin/sh /opt/nexora/deploy/compose/scripts/backup.sh --keep 14
```

```ini
# /etc/systemd/system/nexora-backup.timer
[Unit]
Description=Daily NEXORA database backup

[Timer]
OnCalendar=*-*-* 02:30:00
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
```

`systemctl enable --now nexora-backup.timer`; check `systemctl list-timers nexora-backup.timer`
and `journalctl -u nexora-backup.service`. A cron equivalent:
`30 2 * * * NEXORA_ENV_FILE=/etc/nexora/nexora.env /bin/sh /opt/nexora/deploy/compose/scripts/backup.sh --keep 14`.

### After taking it: get it off the host

The scripts do **not** encrypt or copy anything away. Do this yourself, in a job that runs after
the backup:

1. Encrypt before it leaves the host: `age -r <recipient> -o x.dump.age x.dump` (or `gpg --encrypt`).
2. Copy the encrypted file and its `.sha256` to storage in a **different failure domain**
   (another account/region/provider): `rclone copy`, `rsync -e ssh`, object storage with object lock.
3. Never let the only copy live on the database host. Keep the age/gpg private key elsewhere.
4. Alert if the newest dump is older than 1.5x the interval (for example a Prometheus textfile
   metric or a dead-man's-switch check).

## 2. Restore (Docker Compose)

```bash
/opt/nexora/deploy/compose/scripts/restore.sh --yes [--no-start] /var/backups/nexora/nexora-<STAMP>.dump
```

**This replaces the current database content and causes downtime.** It refuses to run without
`--yes`. Order of operations - it stops at the first problem and nothing is modified until step 4:

1. the dump must exist, have a `.sha256` next to it, and match it (exit `65` otherwise);
2. postgres is started if needed and `pg_restore --list` must read the dump (exit `65`);
3. `web` and `control-plane` are stopped;
4. `pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error` runs inside the
   postgres container: all or nothing, a failure leaves the database as it was;
5. migrations run (`docker compose run --rm migrate`), so a dump older than the deployed image is
   brought to its schema (never run a newer schema under an older image);
6. the stack is started and waited for (`up -d --wait`), unless `--no-start`.

Then run the smoke test (`runbook-smoke.md`).

**Security after restoring an older dump.** Users, tokens and sessions come back exactly as they
were when the dump was taken: a token you revoked, or a user you deactivated, **after** that point
is valid again. After every restore: review `GET /api/v1/users` and `GET /api/v1/tokens`, revoke
what should not exist, and if an incident caused the restore, rotate the administrator password
and all service tokens.

### Restore drill on a separate project (no impact on production)

Use a different compose project name and port so volumes and containers are disjoint:

```bash
export COMPOSE_PROJECT_NAME=nexora-drill NEXORA_WEB_PORT=18080 NEXORA_BACKUP_DIR=/tmp/drill
# env file: a copy of production's with the same NEXORA_IMAGE_TAG
cp /var/backups/nexora/nexora-<STAMP>.dump* /tmp/drill/
/opt/nexora/deploy/compose/scripts/restore.sh --yes /tmp/drill/nexora-<STAMP>.dump
# smoke test against http://127.0.0.1:18080, then clean up ONLY the drill project:
docker compose -p nexora-drill --env-file "$NEXORA_ENV_FILE" -f /opt/nexora/deploy/compose/docker-compose.yml down -v
```

## 3. Kubernetes / managed PostgreSQL

The scripts target the compose stack. For a managed database use its snapshots / PITR **and**
logical dumps from a host or throw-away pod that has `postgresql-client-16` and network access.
The application URL uses the SQLAlchemy scheme; strip `+psycopg` for libpq tools:

```bash
DB_URL=$(kubectl -n nexora get secret nexora-secrets -o jsonpath='{.data.NEXORA_DATABASE_URL}' \
  | base64 -d | sed 's/^postgresql+psycopg:/postgresql:/')
pg_dump "$DB_URL" --format=custom --no-owner --no-privileges > "nexora-$(date -u +%Y%m%dT%H%M%SZ).dump"
```

Restore into a **new** database (`createdb`, `pg_restore --dbname <new> --no-owner --exit-on-error`),
update the `database-url` entry in the external secret manager, force a sync
(`kubectl annotate externalsecret nexora-secrets force-sync=$(date +%s) --overwrite`), then
`kubectl -n nexora rollout restart deploy/control-plane`. Run the migration Job if the dump is
older than the deployed image.

## 4. Restore drill checklist (before go-live, then quarterly)

- [ ] Pick the most recent **production** backup, not a fresh one made for the drill.
- [ ] Decrypt it on a machine that is **not** the database host.
- [ ] Restore into an isolated project (section 2, drill) - not over production.
- [ ] `restore.sh` finished with exit 0; `pg_restore --list` shows the expected tables; `alembic_version` is current.
- [ ] Smoke test passes against the drill stack (login, job round trip).
- [ ] Sample records (connections, catalog assets, audit events) match expectations.
- [ ] Measured restore time <= RTO; backup age <= RPO. If not, fix the process, not the target.
- [ ] Revoked tokens / deactivated users re-checked as described above.
- [ ] Result recorded with date and operator (in `docs/status/` or your runbook system).
