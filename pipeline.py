import logging
from typing import Tuple, List, Dict, Any
from .providers.youtube_api import YouTubeApiProvider
from .providers.managed_endpoint import ManagedEndpointProvider
from .providers.asr_api import AsrApiProvider

logger = logging.getLogger(__name__)

# Initialize providers
provider_a = YouTubeApiProvider()
provider_b = ManagedEndpointProvider()
provider_c = AsrApiProvider()

async def fetch_transcript_with_fallback(video_id: str, language: str) -> Tuple[List[Dict[str, Any]], str]:
    """
    Executes the fallback chain to fetch a transcript.
    Returns a tuple of (transcript_data, source_name).
    """
    
    # Provider A
    try:
        data = await provider_a.fetch(video_id, language)
        return data, "provider_a"
    except Exception as e:
        logger.warning(f"Fallback triggered: Provider A failed for {video_id}: {e}")

    # Provider B
    try:
        data = await provider_b.fetch(video_id, language)
        return data, "provider_b"
    except Exception as e:
        logger.warning(f"Fallback triggered: Provider B failed for {video_id}: {e}")

    # Provider C (Last Resort)
    try:
        data = await provider_c.fetch(video_id, language)
        return data, "provider_c"
    except Exception as e:
        logger.error(f"All providers failed for {video_id}. Final error: {e}")
        raise Exception(f"Failed to fetch transcript from all providers: {e}")
