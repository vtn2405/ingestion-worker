"""
providers/youtube_api.py — Free YouTube transcript provider (Provider A).

Uses the youtube-transcript-api library to fetch captions directly.
Always requests language="en".

Error mapping to domain errors:
  NoTranscriptFound     → VideoHasNoEnglishCaptions  (terminal — do NOT fallback via Supadata)
  TranscriptsDisabled   → VideoHasNoCaptions          (terminal)
  VideoUnavailable      → VideoNotAccessible           (terminal)
  Any other exception   → ProviderTemporarilyUnavailable (transient — pipeline will try Supadata)

Circuit breaker:
  After PROVIDER_A_MAX_FAILS (default 3) consecutive transient failures,
  Provider A is put into cooldown for PROVIDER_A_COOLDOWN_SEC (default 300 s).
  Terminal errors do NOT increment the fail counter.
"""

from __future__ import annotations

import logging
import os
import time
from typing import List, Dict, Any

from youtube_transcript_api import (
    YouTubeTranscriptApi,
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
)

from .base import TranscriptProvider
from .errors import (
    ProviderTemporarilyUnavailable,
    VideoHasNoCaptions,
    VideoHasNoEnglishCaptions,
    VideoNotAccessible,
)

logger = logging.getLogger(__name__)


class YouTubeApiProvider(TranscriptProvider):
    """
    Provider A — free, library-based. First in the fallback chain.
    Raises domain errors so pipeline.py knows whether to fallback or stop.
    """

    def __init__(self):
        self.fail_count = 0
        self.max_fails = int(os.environ.get("PROVIDER_A_MAX_FAILS", "3"))
        self.skip_until: float = 0.0
        self.cooldown_seconds = int(
            os.environ.get("PROVIDER_A_COOLDOWN_SEC", "300")
        )

    async def fetch(self, video_id: str, language: str) -> List[Dict[str, Any]]:
        """
        The `language` arg is kept for interface compatibility but is always
        overridden to "en" per product spec.
        """
        now = time.time()
        if now < self.skip_until:
            remaining = int(self.skip_until - now)
            logger.warning(
                "[youtube_api] Circuit breaker open for %ds — skipping Provider A",
                remaining,
            )
            raise ProviderTemporarilyUnavailable(
                f"Provider A circuit breaker open for {remaining}s more",
                provider="youtube_api",
            )

        try:
            logger.info("[youtube_api] Fetching transcript for video_id=%s", video_id)
            api = YouTubeTranscriptApi()
            transcript = api.fetch(video_id, languages=["en"])

            # Reset circuit breaker on success
            self.fail_count = 0

            return [
                {
                    "text": s.text,
                    "start": s.start,
                    "duration": s.duration,
                }
                for s in transcript.snippets
            ]

        # ── Terminal errors — do NOT increment fail counter ───────────────────
        except NoTranscriptFound as exc:
            logger.warning(
                "[youtube_api] No English transcript found for video %s: %s",
                video_id,
                exc,
            )
            raise VideoHasNoEnglishCaptions(
                f"No English transcript available for video {video_id}",
                provider="youtube_api",
            ) from exc

        except TranscriptsDisabled as exc:
            logger.warning(
                "[youtube_api] Transcripts disabled for video %s: %s", video_id, exc
            )
            raise VideoHasNoCaptions(
                f"Transcripts are disabled for video {video_id}",
                provider="youtube_api",
            ) from exc

        except VideoUnavailable as exc:
            logger.warning(
                "[youtube_api] Video %s unavailable: %s", video_id, exc
            )
            raise VideoNotAccessible(
                f"Video {video_id} is unavailable or private",
                provider="youtube_api",
            ) from exc

        # ── Transient errors — increment circuit breaker ──────────────────────
        except Exception as exc:
            self.fail_count += 1
            logger.error(
                "[youtube_api] Transient failure for video %s (fail_count=%d): %s",
                video_id,
                self.fail_count,
                exc,
            )
            if self.fail_count >= self.max_fails:
                self.skip_until = time.time() + self.cooldown_seconds
                logger.error(
                    "[youtube_api] Circuit breaker tripped — cooling down for %ds",
                    self.cooldown_seconds,
                )
            raise ProviderTemporarilyUnavailable(
                f"Provider A transient error for video {video_id}: {exc}",
                provider="youtube_api",
            ) from exc
