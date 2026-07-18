"""
pipeline.py — Transcript fetch orchestrator for the Ingestion Worker.

Fallback chain:
  Provider A (youtube_transcript_api, free)
      ↓  only if ProviderTemporarilyUnavailable
  Provider B (Supadata, paid)
      ↓  terminal domain error → propagate immediately

Rules:
  - If Provider A raises a TERMINAL domain error (VideoHasNoCaptions,
    VideoHasNoEnglishCaptions, VideoNotAccessible), the pipeline stops
    immediately. Calling Supadata would not change the outcome.
  - If Provider A raises ProviderTemporarilyUnavailable (IP block, network
    error, circuit breaker open), the pipeline falls through to Provider B.
  - Provider B domain errors are always propagated as-is.
  - There is NO Provider C / ASR / audio-download fallback.
"""

from __future__ import annotations

import logging
from typing import Tuple, List, Dict, Any

from providers.youtube_api import YouTubeApiProvider
from providers.managed_endpoint import ManagedEndpointProvider
from providers.errors import (
    TranscriptDomainError,
    ProviderTemporarilyUnavailable,
)

logger = logging.getLogger(__name__)

# Singleton provider instances (shared circuit breaker state across requests)
_provider_a = YouTubeApiProvider()
_provider_b = ManagedEndpointProvider()


async def fetch_transcript_with_fallback(
    video_id: str,
    language: str,
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Attempt to fetch a transcript using the two-provider chain.

    Returns:
        (transcript_segments, source_name) on success.

    Raises:
        TranscriptDomainError subclass on terminal failure.
        The `code` attribute on the exception maps to a UI-displayable error key.
    """

    # ── Provider A: youtube_transcript_api ────────────────────────────────────
    try:
        segments = await _provider_a.fetch(video_id, language)
        logger.info(
            "[pipeline] Transcript fetched from Provider A for video %s (%d segments)",
            video_id,
            len(segments),
        )
        return segments, "provider_a"

    except ProviderTemporarilyUnavailable as exc:
        # Transient failure — safe to try Provider B
        logger.warning(
            "[pipeline] Provider A temporarily unavailable for video %s: %s — falling back to Provider B",
            video_id,
            exc,
        )

    except TranscriptDomainError:
        # Terminal domain error (no captions, video inaccessible, wrong language…)
        # Supadata won't have a different answer. Stop here and propagate.
        logger.warning(
            "[pipeline] Provider A raised terminal error for video %s — NOT falling back",
            video_id,
        )
        raise

    # ── Provider B: Supadata ──────────────────────────────────────────────────
    # Reached only if Provider A raised ProviderTemporarilyUnavailable.
    try:
        segments = await _provider_b.fetch(video_id, language)
        logger.info(
            "[pipeline] Transcript fetched from Provider B (Supadata) for video %s (%d segments)",
            video_id,
            len(segments),
        )
        return segments, "provider_b"

    except TranscriptDomainError:
        # Both transient and terminal errors from Provider B are propagated as-is.
        logger.error(
            "[pipeline] Provider B also failed for video %s — no more providers",
            video_id,
        )
        raise
