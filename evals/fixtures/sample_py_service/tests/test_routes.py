"""Tests for sample_py_service routes."""

from sample_py_service.api.routes import get_job_status, list_jobs


def test_list_jobs() -> None:
    assert list_jobs() == []


def test_get_job_status() -> None:
    res = get_job_status("job-1")
    assert res.job_id == "job-1"
    assert res.status == "completed"
