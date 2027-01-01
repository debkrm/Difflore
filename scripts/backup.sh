#!/usr/bin/env bash
set -euo pipefail

# Difflore PostgreSQL + Qdrant backup script.
# Usage: ./scripts/backup.sh [backup_dir]

BACKUP_ROOT="${1:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET_DIR="${BACKUP_ROOT}/${TIMESTAMP}"
mkdir -p "${TARGET_DIR}"

POSTGRES_USER="${POSTGRES_USER:-difflore}"
POSTGRES_DB="${POSTGRES_DB:-difflore}"
QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
QDRANT_COLLECTION="${QDRANT_COLLECTION_NAME:-difflore_chunks}"

echo "[backup] Dumping PostgreSQL database '${POSTGRES_DB}'..."
if command -v docker >/dev/null 2>&1 && docker compose ps -q postgres >/dev/null 2>&1 && [ -n "$(docker compose ps -q postgres)" ]; then
  docker compose exec -T postgres pg_dump -U "${POSTGRES_USER}" -Fc "${POSTGRES_DB}" > "${TARGET_DIR}/postgres.dump"
else
  pg_dump -U "${POSTGRES_USER}" -Fc "${POSTGRES_DB}" > "${TARGET_DIR}/postgres.dump"
fi

echo "[backup] Creating Qdrant snapshot for collection '${QDRANT_COLLECTION}'..."
if curl -fsS "${QDRANT_URL}/healthz" >/dev/null 2>&1; then
  SNAP_JSON="$(curl -fsS -X POST "${QDRANT_URL}/collections/${QDRANT_COLLECTION}/snapshots")"
  SNAP_NAME="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["name"])' <<< "${SNAP_JSON}")"
  curl -fsS "${QDRANT_URL}/collections/${QDRANT_COLLECTION}/snapshots/${SNAP_NAME}" -o "${TARGET_DIR}/qdrant-${QDRANT_COLLECTION}.snapshot"
elif command -v docker >/dev/null 2>&1 && docker compose ps -q api >/dev/null 2>&1 && [ -n "$(docker compose ps -q api)" ]; then
  docker compose exec -T -e QDRANT_COLLECTION_NAME="${QDRANT_COLLECTION}" api python -c '
import os, sys, httpx
col = os.environ.get("QDRANT_COLLECTION_NAME", "difflore_chunks")
base = "http://qdrant:6333"
with httpx.Client(timeout=120.0) as client:
    r = client.post(f"{base}/collections/{col}/snapshots")
    r.raise_for_status()
    snap = r.json()["result"]["name"]
    with client.stream("GET", f"{base}/collections/{col}/snapshots/{snap}") as dl:
        dl.raise_for_status()
        for chunk in dl.iter_bytes():
            sys.stdout.buffer.write(chunk)
' > "${TARGET_DIR}/qdrant-${QDRANT_COLLECTION}.snapshot"
else
  echo "[backup] ERROR: Qdrant is unreachable at ${QDRANT_URL} and no running Compose api service found" >&2
  exit 1
fi

(cd "${TARGET_DIR}" && sha256sum "postgres.dump" "qdrant-${QDRANT_COLLECTION}.snapshot" > "SHA256SUMS")
echo "[backup] Completed: ${TARGET_DIR}"
