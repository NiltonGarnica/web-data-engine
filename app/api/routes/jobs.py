import asyncio
from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import RequiredCatalogDep
from app.schemas.jobs import JobInfo

router = APIRouter(tags=["jobs"])


@router.get("/jobs/{job_id}")
async def get_job(job_id: UUID, catalog: RequiredCatalogDep) -> JobInfo:
    return await asyncio.to_thread(catalog.job, job_id)
