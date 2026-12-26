"""CLI commands for incremental and full repository indexing."""

from __future__ import annotations

import argparse
import json
import sys
import uuid

from difflore.core.config import get_settings
from difflore.db.session import get_session_factory
from difflore.rag.indexer import RepositoryIndexer
from difflore.storage.local import LocalArtifactStorage


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="difflore-index", description="Difflore repository indexer"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("index", "reindex"):
        p = sub.add_parser(cmd_name, help=f"Run {cmd_name} for a registered repository")
        p.add_argument("--repository-id", required=True, help="Registered repository UUID")
        p.add_argument("--clone-url", required=True, help="Git URL or local repository path")
        p.add_argument("--branch", default=None, help="Target branch name")
        p.add_argument("--commit-sha", default=None, help="Pinned commit SHA")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    storage = LocalArtifactStorage(settings.artifact_storage_path)
    mode = "full" if args.command == "reindex" else "incremental"

    with get_session_factory()() as session:
        indexer = RepositoryIndexer(session, storage, settings=settings)
        summary, _ = indexer.index_repository(
            repository_id=uuid.UUID(args.repository_id),
            clone_url=args.clone_url,
            branch_name=args.branch,
            commit_sha=args.commit_sha,
            mode=mode,
        )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
