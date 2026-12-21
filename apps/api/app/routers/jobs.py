"""
Jobs API endpoints.

Provides ability to trigger background tasks and check their status.
"""

import logging
from typing import Annotated

from celery import Celery
from celery.exceptions import CeleryError
from celery.result import AsyncResult
from fastapi import APIRouter, Body, Depends, HTTPException
from kombu.exceptions import OperationalError as KombuOperationalError
from pydantic import BaseModel

from apps.api.app.config import get_settings
from apps.api.app.core.auth import require_operator
from apps.api.app.core.rate_limit import RateLimiter
from apps.api.app.core.security import get_api_key
from apps.api.app.schemas.jobs import (
    JobCancelResponse,
    JobQueuedResponse,
    JobStatusResponse,
)

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(
    dependencies=[Depends(get_api_key), Depends(RateLimiter(times=30, seconds=60))]
)

# Create Celery client (connects to broker)
celery_app = Celery(
    "app-idea-miner",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)


class IngestJobRequest(BaseModel):
    """Request model for ingestion job."""

    source: str | None = None
    force: bool = False


class ReclusterJobRequest(BaseModel):
    """Request model for reclustering job."""

    min_quality: float = 0.3
    min_cluster_size: int = 2
    force: bool = True


@router.post(
    "/ingest",
    response_model=JobQueuedResponse,
    dependencies=[Depends(require_operator)],
    responses={400: {"description": "Bad request"}},
)
async def trigger_ingestion(
    request: Annotated[IngestJobRequest, Body()] = IngestJobRequest(),
):
    """
    Trigger a new ingestion job.

    Fetches posts from configured sources and processes them.
    """
    logger.info(
        f"Triggering ingestion job (source={request.source}, force={request.force})"
    )

    # Trigger the appropriate ingestion task
    if request.source:
        # Source-specific ingestion (not implemented yet)
        raise HTTPException(
            status_code=400, detail="Source-specific ingestion not yet implemented"
        )
    else:
        task = celery_app.send_task(
            "apps.worker.tasks.ingestion.run_ingestion_cycle", queue="ingestion"
        )

    logger.info(f"Ingestion job queued: {task.id}")

    return {
        "job_id": task.id,
        "status": "queued",
        "estimated_duration": "30s",
        "message": "Ingestion job started successfully",
    }


class ProcessJobRequest(BaseModel):
    """Request model for processing job."""

    batch_size: int = 100
    min_quality: float = 0.3


@router.post(
    "/process",
    response_model=JobQueuedResponse,
    dependencies=[Depends(require_operator)],
)
async def trigger_processing(
    request: Annotated[ProcessJobRequest, Body()] = ProcessJobRequest(),
):
    """
    Trigger processing of raw posts into ideas.

    Processes unprocessed posts using NLP to extract ideas.
    """
    logger.info(
        f"Triggering processing job (batch_size={request.batch_size}, min_quality={request.min_quality})"
    )

    # Trigger processing task by name
    task = celery_app.send_task(
        "apps.worker.tasks.processing.process_raw_posts",
        kwargs={
            "batch_size": request.batch_size,
            "min_quality": request.min_quality,
        },
        queue="processing",
    )

    logger.info(f"Processing job queued: {task.id}")

    return {
        "job_id": task.id,
        "status": "queued",
        "estimated_duration": "60s",
        "message": "Processing job started successfully",
    }


@router.post(
    "/recluster",
    response_model=JobQueuedResponse,
    dependencies=[Depends(require_operator)],
)
async def trigger_reclustering(
    request: Annotated[ReclusterJobRequest, Body()] = ReclusterJobRequest(),
):
    """
    Trigger re-clustering of all ideas.

    Deletes existing clusters and re-runs clustering from scratch.
    """
    logger.info(
        f"Triggering reclustering job "
        f"(min_quality={request.min_quality}, min_cluster_size={request.min_cluster_size}, force={request.force})"
    )

    # Trigger clustering task by name with parameters
    task = celery_app.send_task(
        "apps.worker.tasks.clustering.run_clustering",
        kwargs={
            "min_quality": request.min_quality,
            "min_cluster_size": request.min_cluster_size,
            "recreate_clusters": request.force,
        },
        queue="clustering",
    )

    logger.info(f"Reclustering job queued: {task.id}")

    return {
        "job_id": task.id,
        "status": "queued",
        "estimated_duration": "60s",
        "message": "Reclustering job started successfully",
    }


@router.get(
    "/{job_id}",
    response_model=JobStatusResponse,
    responses={
        503: {"description": "Message broker unavailable"},
        500: {"description": "Failed to check job status"},
    },
)
async def get_job_status(job_id: str):
    """
    Check the status of a background job.

    Returns job status, progress, and results (if completed).
    """
    try:
        # Get task result from Celery
        result = AsyncResult(job_id, app=celery_app)

        # Determine status
        if result.state == "PENDING":
            status = "pending"
            response = {
                "job_id": job_id,
                "status": status,
                "message": "Job is waiting to be executed",
            }
        elif result.state == "STARTED":
            status = "running"
            response = {
                "job_id": job_id,
                "status": status,
                "message": "Job is currently running",
            }
        elif result.state == "SUCCESS":
            status = "completed"
            response = {
                "job_id": job_id,
                "status": status,
                "result": result.result,
                "message": "Job completed successfully",
            }
        elif result.state == "FAILURE":
            status = "failed"
            response = {
                "job_id": job_id,
                "status": status,
                "error": str(result.info),
                "message": "Job failed with an error",
            }
        elif result.state == "RETRY":
            status = "retrying"
            response = {
                "job_id": job_id,
                "status": status,
                "message": "Job is being retried after a failure",
            }
        else:
            status = result.state.lower()
            response = {
                "job_id": job_id,
                "status": status,
                "message": f"Job status: {result.state}",
            }

        logger.info(f"Job {job_id} status: {status}")

        return response

    except KombuOperationalError as e:
        logger.error(f"Broker connection error checking job {job_id}: {e}")
        raise HTTPException(status_code=503, detail="Message broker unavailable")
    except CeleryError as e:
        logger.error(f"Celery error checking job {job_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to check job status")


@router.delete(
    "/{job_id}",
    response_model=JobCancelResponse,
    dependencies=[Depends(require_operator)],
    responses={
        503: {"description": "Message broker unavailable"},
        500: {"description": "Failed to cancel job"},
    },
)
async def cancel_job(job_id: str):
    """
    Cancel a running or pending job.

    Note: Some jobs may not be immediately cancellable if already started.
    """
    try:
        result = AsyncResult(job_id, app=celery_app)

        # Revoke the task
        result.revoke(terminate=True)

        logger.info(f"Job {job_id} cancelled")

        return {
            "job_id": job_id,
            "status": "cancelled",
            "message": "Job cancellation requested",
        }

    except KombuOperationalError as e:
        logger.error(f"Broker connection error cancelling job {job_id}: {e}")
        raise HTTPException(status_code=503, detail="Message broker unavailable")
    except CeleryError as e:
        logger.error(f"Celery error cancelling job {job_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to cancel job")
