"""Schemas for sample_py_service benchmark fixture."""

from pydantic import BaseModel


class JobStatusResponse(BaseModel):
    """Status payload for a background job."""

    job_id: str
    status: str
    progress: int
