# Upgrade and rollback

Principles:

1. **Immutable tags.** An upgrade means pointing the deployment at a different image tag that CI
   built, scanned and published (the git SHA of a release). Nothing is built on the server;
   `latest` is never used (`upgrade.sh` refuses floating tags).
2. **Backup first.** Take and verify a backup (`backup-restore.md`) before any upgrade; for
   compose, `upgrade.sh` does it for you.
3. **Migrations before rollout.** The database is migrated by the one-shot migration step
   *before* new application containers take traffic.
4. **Expand / contract.** Schema changes are shipped so that the previous release still works
   against the new schema (below). This is what makes application rollback safe.

## Migration policy (expand / contract)

| Release | Allowed in the migration | Application behaviour |
|---------|--------------------------|----------------------|
| N (expand) | add tables, add **nullable** columns / columns with defaults, add indexes (`CONCURRENTLY` where large), add new constraints as `NOT VALID` then validate later | N writes both old and new shape if needed; N-1 keeps working |
| N+1 (contract) | drop columns/tables, tighten constraints, remove the compatibility code | only after N has run everywhere and N-1 can no longer be rolled back to |

Rules for reviewers of any change under `services/control-plane/src/nexora_control_plane/migrations/`:

* no destructive statement in the same release that stops using the data;
* no long exclusive locks on large tables without a plan;
* migrations are forward-only in production; `migrate downgrade` exists as a **last resort** only
  (below), never as the rollback mechanism;
* each migration must run on an empty database and on a database populated at the previous
  revision (CI tests the real upgrade `0001 -> head` on SQLite and on PostgreSQL).

## Upgrade: Docker Compose (`upgrade.sh`)

```bash
export NEXORA_ENV_FILE=/etc/nexora/nexora.env          # default
/opt/nexora/deploy/compose/scripts/upgrade.sh [--no-backup] [--backup-dir DIR] <new-image-tag>
```

`<new-image-tag>` is the tag of a published release (the full git SHA, or a version like
`1.2.3`); floating tags such as `latest`, `stable`, `main` are refused (exit 64). Check out the
matching commit of this repository first so the compose files match the images.

What it does, in order:

1. reads the current `NEXORA_IMAGE_TAG` from the env file (the rollback target); upgrading to the
   tag already in use does nothing;
2. takes a database backup with `backup.sh` (skip with `--no-backup`). **A failed backup aborts
   the upgrade before anything has changed;**
3. keeps a copy of the env file as `<env file>.bak-<UTC timestamp>` (mode 0600, never overwritten)
   and switches `NEXORA_IMAGE_TAG` by writing a temporary file and renaming it - the env file is
   never edited in place;
4. `docker compose pull` (skipped when `NEXORA_SKIP_PULL=1`, for locally built / CI images),
   `docker compose run --rm migrate`, `docker compose up -d --wait --remove-orphans`, then the
   smoke test (`runbook-smoke.md`);
5. **if any step of 4 fails, the previous tag is restored automatically**, the stack is brought
   up again on it and the smoke test is re-run.

Smoke-test credentials: the script uses `NEXORA_SMOKE_TOKEN` (a service token with the
`operator` or `admin` role, from the env file or the environment) if present, otherwise it logs in
with `NEXORA_BOOTSTRAP_ADMIN_USERNAME` / `NEXORA_BOOTSTRAP_ADMIN_PASSWORD` from the env file. After
you have rotated the bootstrap password (`secrets.md`), create a service token and add
`NEXORA_SMOKE_TOKEN=...` to the env file, otherwise the post-upgrade smoke test cannot log in and
every upgrade would roll back.

Other variables: `NEXORA_COMPOSE_DIR`, `NEXORA_COMPOSE_OVERRIDE`, `NEXORA_SMOKE_BASE_URL`
(default `http://127.0.0.1:$NEXORA_WEB_PORT`), `NEXORA_SMOKE_SCRIPT`, `PYTHON`.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | upgraded (or already on that tag) |
| 1 | failed and **rolled back** (the stack is healthy on the previous tag), or the backup failed and nothing changed |
| 2 | failed **and** the rollback failed: manual action required (the message names the env copy and the backup) |
| 64 / 66 | usage error / env file or `NEXORA_IMAGE_TAG` missing |

Manual rollback to an older tag at any time: `upgrade.sh <older-tag>` (same safety net).

## Upgrade: Kubernetes (kustomize)

```bash
# the release attaches k8s-<env>.yaml: the overlay rendered with owner + tag substituted
kubectl -n nexora delete job nexora-migrate --ignore-not-found      # Jobs are immutable
kubectl apply -f k8s-production.yaml
kubectl -n nexora wait --for=condition=complete job/nexora-migrate --timeout=10m
kubectl -n nexora rollout status deploy/control-plane --timeout=10m
kubectl -n nexora rollout status deploy/web --timeout=10m
```

The Deployments also roll out during `apply`; this is safe because migrations are expand-only
and the application tolerates the old schema until the Job finishes. If the Job fails, stop: do
not proceed; pause the rollout (`kubectl rollout pause deploy/control-plane`) before applying
when a migration is risky. Then run the smoke test through a port-forward.

## Upgrade: Helm

```bash
helm upgrade nexora deploy/helm/nexora -n nexora --reuse-values \
  --set image.tag=<new-git-sha> --atomic --timeout 10m
```

The pre-upgrade hook Job runs the migration; a failed hook fails the upgrade and, with
`--atomic`, rolls the release back automatically.

## Rollback

### Application only (the normal case)

Safe when the failed release only contained expand-style migrations (every migration so far).

* **Compose:** automatic in `upgrade.sh`, or `upgrade.sh <previous-tag>`.
* **Kustomize:** re-render the overlay with the previous SHA and apply, or
  `kubectl -n nexora rollout undo deploy/control-plane deploy/web`.
* **Helm:** `helm rollback nexora <revision> -n nexora` (`helm history nexora` lists revisions).

### Database: restore from backup

The schema is **not** rolled back. If a release shipped a destructive/contract migration or the
data was damaged:

1. Stop traffic (`docker compose stop control-plane web` / scale deployments to 0).
2. Restore the backup taken before the upgrade (`restore.sh --yes <dump>`, see
   `backup-restore.md`; Kubernetes: restore into a new database).
3. Redeploy the previous image tag against the restored database.
4. Run the smoke test, re-check users/tokens (an older dump can resurrect revoked tokens) and
   record the incident (data written after the backup is lost: communicate it).

### Database: `migrate downgrade` (last resort)

```bash
docker compose --env-file /etc/nexora/nexora.env run --rm migrate \
  python -m nexora_control_plane.migrate downgrade <revision>
```

Only when there is no usable backup and you understand the effect: `downgrade` **drops tables and
columns** (revision `0002` removes users, tokens, catalog assets and jobs). It is exercised by
the test-suite on an empty schema, not on production data. Prefer restoring a backup.

### Decision table

| Symptom | Action |
|---------|--------|
| migration step failed | `upgrade.sh` rolled back already; fix forward, DB unchanged if the migration is transactional |
| new version unhealthy, migration was expand-only | application rollback (automatic with `upgrade.sh`) |
| new version corrupted data / destructive migration applied | database restore + previous tag |
| smoke test fails after upgrade | application rollback first, diagnose afterwards |
| `upgrade.sh` exit code 2 | follow the message: restore the env copy, `docker compose up -d`, restore the database backup if data is affected |
