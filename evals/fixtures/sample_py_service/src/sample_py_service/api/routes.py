"""FastAPI routes for sample_py_service benchmark fixture."""

from fastapi import APIRouter

from sample_py_service.api.schemas import JobStatusResponse

router = APIRouter(prefix="/v1")


@router.get("/jobs")
def list_jobs() -> list[JobStatusResponse]:
    """List recent jobs."""
    return []


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job_status(job_id: str) -> JobStatusResponse:
    """Return status for a specific job."""
    return JobStatusResponse(job_id=job_id, status="completed", progress=100)
