import logging
import os
import time
from typing import List, Dict, Any
from youtube_transcript_api import YouTubeTranscriptApi
from .base import TranscriptProvider

logger = logging.getLogger(__name__)

class YouTubeApiProvider(TranscriptProvider):
    def __init__(self):
        # MVP Circuit breaker state
        self.fail_count = 0
        self.max_fails = int(os.environ.get("PROVIDER_A_MAX_FAILS", "3"))
        self.skip_until = 0 # Unix timestamp
        self.cooldown_seconds = int(os.environ.get("PROVIDER_A_COOLDOWN_SEC", "300"))
        
        # Proxy setup
        proxy_url = os.environ.get("RESIDENTIAL_PROXY_URL")
        self.proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None

    async def fetch(self, video_id: str, language: str) -> List[Dict[str, Any]]:
        now = time.time()
        if now < self.skip_until:
            logger.warning(f"Provider A is in cooldown until {self.skip_until}. Skipping.")
            raise Exception("Provider A circuit breaker open")

        try:
            logger.info(f"Fetching from Provider A for {video_id} (proxies: {bool(self.proxies)})")
            # In a real async env we'd use run_in_executor, but this is a rough implementation
            transcript_list = YouTubeTranscriptApi.list_transcripts(video_id, proxies=self.proxies)
            
            # Find the requested language or fallback
            try:
                transcript = transcript_list.find_manually_created_transcript([language, "en"])
            except Exception:
                try:
                    transcript = transcript_list.find_generated_transcript([language, "en"])
                except Exception:
                    # Last resort, just grab anything and translate if we have to, 
                    # but for MVP just grab the first available
                    transcript = next(iter(transcript_list))
            
            raw_data = transcript.fetch()
            
            # Reset circuit breaker on success
            self.fail_count = 0
            
            return raw_data
            
        except Exception as e:
            self.fail_count += 1
            logger.error(f"Provider A failed: {e}. Fail count: {self.fail_count}")
            if self.fail_count >= self.max_fails:
                self.skip_until = time.time() + self.cooldown_seconds
                logger.error(f"Provider A circuit breaker tripped for {self.cooldown_seconds}s")
            raise
