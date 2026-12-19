"""RQ worker entrypoint for Difflore."""

from __future__ import annotations

import logging

from rq import Worker

from difflore.core.config import get_settings
from difflore.core.logging import configure_logging
from difflore.core.redis_client import get_redis_client

logger = logging.getLogger(__name__)


def run_worker() -> None:
    """Start the RQ worker listening on the configured queue."""
    settings = get_settings()
    configure_logging(settings.difflore_log_level)
    redis_conn = get_redis_client(settings.redis_url, decode_responses=False)
    logger.info("Starting Difflore RQ worker", extra={"queue": settings.rq_queue_name})
    worker = Worker([settings.rq_queue_name], connection=redis_conn)
    worker.work(with_scheduler=False)


if __name__ == "__main__":
    run_worker()
