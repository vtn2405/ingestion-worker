from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel
import uuid
import time
import logging
from pipeline import fetch_transcript_with_fallback
from cache import get_cached_transcript, set_cached_transcript
from providers.errors import TranscriptDomainError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Transcript Ingestion Worker")

class IngestRequest(BaseModel):
    video_id: str
    language_preference: str = "en"
    force_refresh: bool = False

class JobStatusResponse(BaseModel):
    job_id: str
    video_id: str
    status: str  # pending, fetching, ready, failed
    source: str | None = None  # cache | provider_a | provider_b
    error: str | None = None
    error_code: str | None = None  # Domain-level code for UI: VIDEO_HAS_NO_CAPTIONS, etc.

# In-memory store for active jobs (MVP idempotency)
# Key: f"{video_id}_{language}"
# Value: job_id
active_jobs: dict[str, str] = {}

# In-memory store for job statuses (MVP)
# Key: job_id
# Value: JobStatusResponse dictionary
job_store: dict[str, dict] = {}

async def process_ingestion(job_id: str, request: IngestRequest):
    """Background task to process the transcript fetch."""
    try:
        job_store[job_id]["status"] = "fetching"
        logger.info(f"Job {job_id}: Started fetching for {request.video_id}")

        transcript_data, source = await fetch_transcript_with_fallback(
            request.video_id, request.language_preference
        )

        # Save to cache
        set_cached_transcript(request.video_id, request.language_preference, transcript_data)

        job_store[job_id]["status"] = "ready"
        job_store[job_id]["source"] = source
        logger.info(f"Job {job_id}: Completed successfully from {source}")

    except TranscriptDomainError as e:
        # Structured domain error — frontend can read error_code for specific messaging
        job_store[job_id]["status"] = "failed"
        job_store[job_id]["error"] = str(e)
        job_store[job_id]["error_code"] = e.code
        logger.warning(f"Job {job_id}: Domain error [{e.code}] — {e}")

    except Exception as e:
        job_store[job_id]["status"] = "failed"
        job_store[job_id]["error"] = str(e)
        job_store[job_id]["error_code"] = "PROVIDER_TEMPORARILY_UNAVAILABLE"
        logger.error(f"Job {job_id}: Unexpected error — {e}")
    finally:
        # Cleanup active job map so future requests can trigger again if needed
        # (Though usually cache will catch it next time)
        job_key = f"{request.video_id}_{request.language_preference}"
        if job_key in active_jobs and active_jobs[job_key] == job_id:
            del active_jobs[job_key]


@app.post("/api/ingest")
async def ingest_video(request: IngestRequest, background_tasks: BackgroundTasks):
    job_key = f"{request.video_id}_{request.language_preference}"
    
    # 1. Idempotency Check
    if not request.force_refresh and job_key in active_jobs:
        existing_job_id = active_jobs[job_key]
        logger.info(f"Idempotency hit: Returning existing job {existing_job_id} for {job_key}")
        return {"job_id": existing_job_id}

    # 2. Check Cache
    if not request.force_refresh:
        cached_transcript = get_cached_transcript(request.video_id, request.language_preference)
        if cached_transcript:
            logger.info(f"Cache hit for {job_key}")
            job_id = str(uuid.uuid4())
            job_store[job_id] = {
                "job_id": job_id,
                "video_id": request.video_id,
                "status": "ready",
                "source": "cache",
                "error": None
            }
            return {"job_id": job_id}
    
    job_id = str(uuid.uuid4())
    active_jobs[job_key] = job_id
    
    job_store[job_id] = {
        "job_id": job_id,
        "video_id": request.video_id,
        "status": "pending",
        "source": None,
        "error": None,
        "error_code": None,
    }
    
    background_tasks.add_task(process_ingestion, job_id, request)
    return {"job_id": job_id}


@app.get("/api/ingest/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    if job_id not in job_store:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return job_store[job_id]

@app.get("/api/transcript/{video_id}")
async def get_transcript_data(video_id: str, lang: str = "en"):
    """
    Retrieve the raw transcript data for a completed video ingestion.
    """
    transcript = get_cached_transcript(video_id, lang)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found or not ready yet")
    return transcript

@app.get("/health")
async def health():
    return {"status": "ok"}
