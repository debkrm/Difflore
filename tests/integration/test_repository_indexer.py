"""Integration tests for isolated Git cloning, incremental indexing, and failure isolation."""

from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from difflore.db.base import Base
from difflore.db.models import CodeChunk, IndexedFile, IndexingJob, Repository, User, Workspace
from difflore.rag import indexer as indexer_module
from difflore.rag.indexer import RepositoryIndexer
from difflore.storage.local import LocalArtifactStorage

pytestmark = pytest.mark.integration


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_sample_repo(repo_dir: Path) -> tuple[str, str]:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Test User")
    _git(repo_dir, "config", "user.email", "test@example.com")

    (repo_dir / "app.py").write_text(
        "class Engine:\n    def start(self) -> str:\n        return 'ok'\n",
        encoding="utf-8",
    )
    (repo_dir / "README.md").write_text("# App\n\nDocs\n", encoding="utf-8")
    (repo_dir / "delete_me.py").write_text("def old_fn():\n    return 1\n", encoding="utf-8")
    (repo_dir / ".env").write_text("SECRET=should-never-index\n", encoding="utf-8")
    (repo_dir / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")

    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "initial commit")
    commit1 = _git(repo_dir, "rev-parse", "HEAD")

    (repo_dir / "app.py").write_text(
        "class Engine:\n    def start(self) -> str:\n        return 'running'\n\n"
        "def ping() -> bool:\n    return True\n",
        encoding="utf-8",
    )
    (repo_dir / "added.ts").write_text(
        "export function greet(name: string): string { return name; }\n",
        encoding="utf-8",
    )
    (repo_dir / "delete_me.py").unlink()
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "second commit")
    commit2 = _git(repo_dir, "rev-parse", "HEAD")
    return commit1, commit2


def _make_session(tmp_path: Path) -> Session:
    db_path = tmp_path / "indexer.db"
    engine = create_engine(f"sqlite+pysqlite:///{db_path}", future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return factory()


def _seed_repo(session: Session) -> Repository:
    user = User(external_id=f"u-{uuid.uuid4()}", username="dev")
    session.add(user)
    session.flush()
    ws = Workspace(name="WS", slug=f"ws-{uuid.uuid4().hex[:6]}", owner_user_id=user.id)
    session.add(ws)
    session.flush()
    repo = Repository(
        workspace_id=ws.id,
        owner="debkrm",
        name="sample",
        full_name="debkrm/sample",
        default_branch="main",
    )
    session.add(repo)
    session.commit()
    return repo


def test_incremental_indexing_pinning_and_no_duplicates(tmp_path: Path) -> None:
    remote_dir = tmp_path / "remote"
    commit1, commit2 = _init_sample_repo(remote_dir)
    storage = LocalArtifactStorage(tmp_path / "artifacts")

    with _make_session(tmp_path) as session:
        repo = _seed_repo(session)
        job1 = IndexingJob(
            workspace_id=repo.workspace_id, repository_id=repo.id, job_type="repo_index"
        )
        session.add(job1)
        session.commit()

        idx = RepositoryIndexer(session, storage)
        summary1, artifact1 = idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            commit_sha=commit1,
            mode="incremental",
            job=job1,
            allow_local=True,
        )
        assert summary1["commit_sha"] == commit1
        assert summary1["indexed_files"] == 3
        assert summary1["ignored_files"] == 2  # .env and logo.png
        assert artifact1 is not None
        assert storage.exists(artifact1)

        # Verify parent/child chunk relationship on Engine.start
        method_chunk = session.scalar(
            select(CodeChunk).where(
                CodeChunk.repository_id == repo.id,
                CodeChunk.symbol_name == "Engine.start",
            )
        )
        assert method_chunk is not None
        assert method_chunk.parent_chunk_id is not None
        assert method_chunk.start_line == 2

        chunk_count_before = session.scalar(select(func.count(CodeChunk.id)))

        # Indexing the exact same commit twice must not duplicate chunks
        summary_repeat, _ = idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            commit_sha=commit1,
            mode="incremental",
            allow_local=True,
        )
        assert summary_repeat["indexed_files"] == 0
        assert summary_repeat["skipped_files"] == 3
        assert session.scalar(select(func.count(CodeChunk.id))) == chunk_count_before

        # Advance incrementally to commit2: README.md skipped, app.py + added.ts indexed.
        summary2, _ = idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            commit_sha=commit2,
            mode="incremental",
            allow_local=True,
        )
        assert summary2["commit_sha"] == commit2
        assert summary2["indexed_files"] == 2
        assert summary2["skipped_files"] == 1
        assert summary2["deleted_files"] == 1

        remaining_paths = set(
            session.scalars(
                select(IndexedFile.file_path).where(IndexedFile.repository_id == repo.id)
            ).all()
        )
        assert remaining_paths == {"app.py", "README.md", "added.ts"}


def test_failed_file_does_not_fail_whole_repository_silently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote_dir = tmp_path / "remote_fail"
    commit1, _ = _init_sample_repo(remote_dir)
    storage = LocalArtifactStorage(tmp_path / "artifacts")

    real_chunk_file = indexer_module.chunk_file

    def _failing_chunk_file(rel_path: Path, content_bytes: bytes, **kwargs: object):
        if rel_path.name == "delete_me.py":
            raise RuntimeError("Simulated parser crash")
        return real_chunk_file(rel_path, content_bytes, **kwargs)

    monkeypatch.setattr(indexer_module, "chunk_file", _failing_chunk_file)

    with _make_session(tmp_path) as session:
        repo = _seed_repo(session)
        idx = RepositoryIndexer(session, storage)
        summary, _ = idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            commit_sha=commit1,
            mode="full",
            allow_local=True,
        )
        assert summary["failed_files"] == 1
        assert summary["indexed_files"] == 2

        failed_row = session.scalar(
            select(IndexedFile).where(
                IndexedFile.repository_id == repo.id,
                IndexedFile.file_path == "delete_me.py",
            )
        )
        assert failed_row is not None
        assert failed_row.status == "failed"
        assert "Simulated parser crash" in (failed_row.error_message or "")


def test_symlink_outside_workspace_is_ignored(tmp_path: Path) -> None:
    outside_secret = tmp_path / "outside_secret.txt"
    outside_secret.write_text("TOKEN=outside-file-secret\n", encoding="utf-8")

    remote_dir = tmp_path / "remote_symlink"
    remote_dir.mkdir(parents=True, exist_ok=True)
    _git(remote_dir, "init", "-b", "main")
    _git(remote_dir, "config", "user.name", "Test User")
    _git(remote_dir, "config", "user.email", "test@example.com")
    (remote_dir / "safe.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    (remote_dir / "leak.txt").symlink_to(outside_secret)
    _git(remote_dir, "add", ".")
    _git(remote_dir, "commit", "-m", "add symlink")

    storage = LocalArtifactStorage(tmp_path / "artifacts")
    with _make_session(tmp_path) as session:
        repo = _seed_repo(session)
        idx = RepositoryIndexer(session, storage)
        summary, _ = idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            mode="full",
            allow_local=True,
        )
        assert summary["indexed_files"] == 1
        assert summary["ignored_files"] == 1
        paths = set(
            session.scalars(
                select(IndexedFile.file_path).where(IndexedFile.repository_id == repo.id)
            ).all()
        )
        assert paths == {"safe.py"}


def test_multi_branch_indexing_preserves_both_branches(tmp_path: Path) -> None:
    remote_dir = tmp_path / "remote_branches"
    remote_dir.mkdir(parents=True, exist_ok=True)
    _git(remote_dir, "init", "-b", "main")
    _git(remote_dir, "config", "user.name", "Test User")
    _git(remote_dir, "config", "user.email", "test@example.com")
    (remote_dir / "shared.py").write_text("def shared():\n    return 'v1'\n", encoding="utf-8")
    (remote_dir / "app.py").write_text("def app():\n    return 'main'\n", encoding="utf-8")
    _git(remote_dir, "add", ".")
    _git(remote_dir, "commit", "-m", "main commit")
    main_commit = _git(remote_dir, "rev-parse", "HEAD")

    _git(remote_dir, "checkout", "-b", "feature")
    (remote_dir / "app.py").write_text("def app():\n    return 'feature'\n", encoding="utf-8")
    (remote_dir / "feat.py").write_text("def feat():\n    return True\n", encoding="utf-8")
    _git(remote_dir, "add", ".")
    _git(remote_dir, "commit", "-m", "feature commit")
    feature_commit = _git(remote_dir, "rev-parse", "HEAD")

    storage = LocalArtifactStorage(tmp_path / "artifacts")
    with _make_session(tmp_path) as session:
        repo = _seed_repo(session)
        idx = RepositoryIndexer(session, storage)
        idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            mode="incremental",
            allow_local=True,
        )
        idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="feature",
            mode="incremental",
            allow_local=True,
        )

        main_chunks = list(
            session.scalars(
                select(CodeChunk).where(
                    CodeChunk.repository_id == repo.id,
                    CodeChunk.commit_sha == main_commit,
                )
            ).all()
        )
        feature_chunks = list(
            session.scalars(
                select(CodeChunk).where(
                    CodeChunk.repository_id == repo.id,
                    CodeChunk.commit_sha == feature_commit,
                )
            ).all()
        )
        assert {c.file_path for c in main_chunks} == {"shared.py", "app.py"}
        assert {c.file_path for c in feature_chunks} == {"shared.py", "app.py", "feat.py"}
        assert len({c.branch_id for c in main_chunks}) == 1
        assert len({c.branch_id for c in feature_chunks}) == 1
        assert main_chunks[0].branch_id != feature_chunks[0].branch_id


def test_db_error_in_chunk_persistence_isolated_by_savepoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote_dir = tmp_path / "remote_db_err"
    commit1, _ = _init_sample_repo(remote_dir)
    storage = LocalArtifactStorage(tmp_path / "artifacts")

    with _make_session(tmp_path) as session:
        repo = _seed_repo(session)
        idx = RepositoryIndexer(session, storage)
        real_replace = idx._replace_file_chunks

        def _failing_replace(*, file_path: str, **kwargs: object) -> None:
            if file_path == "delete_me.py":
                raise RuntimeError("Simulated DB chunk persistence error")
            real_replace(file_path=file_path, **kwargs)

        monkeypatch.setattr(idx, "_replace_file_chunks", _failing_replace)

        summary, _ = idx.index_repository(
            repository_id=repo.id,
            clone_url=str(remote_dir),
            branch_name="main",
            commit_sha=commit1,
            mode="full",
            allow_local=True,
        )
        assert summary["failed_files"] == 1
        assert summary["indexed_files"] == 2
        failed_row = session.scalar(
            select(IndexedFile).where(
                IndexedFile.repository_id == repo.id,
                IndexedFile.file_path == "delete_me.py",
            )
        )
        assert failed_row is not None
        assert failed_row.status == "failed"
