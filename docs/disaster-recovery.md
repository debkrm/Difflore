# Difflore Disaster Recovery Procedure

## 1. Recovery Objectives

- **RPO (Recovery Point Objective):** Determined by backup cadence (recommended: hourly or daily automated snapshots of PostgreSQL and Qdrant; Redis AOF enabled for queue durability).
- **RTO (Recovery Time Objective):** < 30 minutes for full PostgreSQL + Qdrant restore from snapshot.

## 2. Backup Procedure

Run `./scripts/backup.sh [backup_dir]`:
1. Dumps PostgreSQL in custom format (`pg_dump -Fc`) to `postgres.dump`.
2. Triggers a Qdrant collection snapshot (`POST /collections/{name}/snapshots`) and downloads it to `qdrant-<collection>.snapshot`.
3. Generates `SHA256SUMS` for integrity verification.

Artifact volume (`./artifacts`) should be backed up alongside database backups using filesystem snapshots or `rsync`.

## 3. Restore Procedure

Run `./scripts/restore.sh <backup_dir>`:
1. Verifies `SHA256SUMS` before modifying any state.
2. Restores PostgreSQL via `pg_restore --clean --if-exists`.
3. Uploads and restores the Qdrant collection snapshot (`POST /collections/{name}/snapshots/upload?wait=true`).
4. Verify system health via `GET /ready` and `GET /health/alerts`.

## 4. Fallback Re-Indexing

If Qdrant snapshots are unavailable, PostgreSQL retains `repositories` and `branches`. Re-enqueue `POST /api/v1/repositories/{repository_id}/index` with `{"mode": "full", ...}` to rebuild vector and BM25 indexes from source Git repositories.
