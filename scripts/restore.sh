#!/usr/bin/env bash
set -euo pipefail

# Difflore PostgreSQL + Qdrant restore script.
# Usage: ./scripts/restore.sh <backup_dir>

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <backup_dir>" >&2
  exit 1
fi

BACKUP_DIR="$1"
POSTGRES_USER="${POSTGRES_USER:-difflore}"
POSTGRES_DB="${POSTGRES_DB:-difflore}"
QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"
QDRANT_COLLECTION="${QDRANT_COLLECTION_NAME:-difflore_chunks}"

if [ -f "${BACKUP_DIR}/SHA256SUMS" ]; then
  echo "[restore] Verifying backup checksums..."
  (cd "${BACKUP_DIR}" && sha256sum -c SHA256SUMS)
fi

echo "[restore] Restoring PostgreSQL database '${POSTGRES_DB}'..."
if command -v docker >/dev/null 2>&1 && docker compose ps -q postgres >/dev/null 2>&1 && [ -n "$(docker compose ps -q postgres)" ]; then
  docker compose exec -T postgres pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --clean --if-exists < "${BACKUP_DIR}/postgres.dump"
else
  pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --clean --if-exists < "${BACKUP_DIR}/postgres.dump"
fi

SNAP_FILE="${BACKUP_DIR}/qdrant-${QDRANT_COLLECTION}.snapshot"
if [ -f "${SNAP_FILE}" ]; then
  echo "[restore] Uploading Qdrant snapshot to '${QDRANT_COLLECTION}'..."
  if curl -fsS "${QDRANT_URL}/healthz" >/dev/null 2>&1; then
    curl -fsS -X POST "${QDRANT_URL}/collections/${QDRANT_COLLECTION}/snapshots/upload?wait=true" \
      -F "snapshot=@${SNAP_FILE}"
  elif command -v docker >/dev/null 2>&1 && docker compose ps -q api >/dev/null 2>&1 && [ -n "$(docker compose ps -q api)" ]; then
    docker compose exec -T -e QDRANT_COLLECTION_NAME="${QDRANT_COLLECTION}" api python -c '
import os, sys, httpx
col = os.environ.get("QDRANT_COLLECTION_NAME", "difflore_chunks")
base = "http://qdrant:6333"
data = sys.stdin.buffer.read()
with httpx.Client(timeout=120.0) as client:
    r = client.post(
        f"{base}/collections/{col}/snapshots/upload?wait=true",
        files={"snapshot": (f"qdrant-{col}.snapshot", data, "application/octet-stream")},
    )
    r.raise_for_status()
' < "${SNAP_FILE}"
  else
    echo "[restore] ERROR: Qdrant is unreachable at ${QDRANT_URL} and no running Compose api service found" >&2
    exit 1
  fi
fi

echo "[restore] Completed from ${BACKUP_DIR}"
