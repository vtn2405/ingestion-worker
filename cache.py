import os
import logging
from typing import Optional, Any
from supabase import create_client, Client

logger = logging.getLogger(__name__)

supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

supabase: Optional[Client] = None
if supabase_url and supabase_key:
    supabase = create_client(supabase_url, supabase_key)
else:
    logger.warning("Supabase credentials not found. Using in-memory cache for MVP.")

# Fallback in-memory cache if Supabase is not configured
# Key: f"{video_id}_{language}"
_memory_transcript_cache: dict[str, list[dict]] = {}
_memory_outline_cache: dict[str, Any] = {}

def get_cached_transcript(video_id: str, language: str) -> Optional[list[dict]]:
    """Retrieve transcript from cache."""
    cache_key = f"{video_id}_{language}"
    
    if supabase:
        try:
            response = supabase.table("transcripts").select("raw_transcript").eq("video_id", video_id).eq("language", language).execute()
            if response.data:
                return response.data[0].get("raw_transcript")
        except Exception as e:
            logger.error(f"Error fetching transcript from Supabase: {e}")
            
    return _memory_transcript_cache.get(cache_key)

def set_cached_transcript(video_id: str, language: str, transcript_data: list[dict]):
    """Save transcript to cache."""
    cache_key = f"{video_id}_{language}"
    
    if supabase:
        try:
            supabase.table("transcripts").upsert({
                "video_id": video_id,
                "language": language,
                "raw_transcript": transcript_data
            }).execute()
        except Exception as e:
            logger.error(f"Error saving transcript to Supabase: {e}")
            
    _memory_transcript_cache[cache_key] = transcript_data

def get_cached_outline(video_id: str, language: str) -> Optional[Any]:
    """Retrieve outline from cache."""
    cache_key = f"{video_id}_{language}"
    
    if supabase:
        try:
            response = supabase.table("outlines").select("structured_outline").eq("video_id", video_id).eq("language", language).execute()
            if response.data:
                return response.data[0].get("structured_outline")
        except Exception as e:
            logger.error(f"Error fetching outline from Supabase: {e}")
            
    return _memory_outline_cache.get(cache_key)

def set_cached_outline(video_id: str, language: str, outline_data: Any):
    """Save outline to cache."""
    cache_key = f"{video_id}_{language}"
    
    if supabase:
        try:
            supabase.table("outlines").upsert({
                "video_id": video_id,
                "language": language,
                "structured_outline": outline_data
            }).execute()
        except Exception as e:
            logger.error(f"Error saving outline to Supabase: {e}")
            
    _memory_outline_cache[cache_key] = outline_data
