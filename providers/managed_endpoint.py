"""
providers/managed_endpoint.py — Supadata transcript provider (Provider B).

Spec:
  - Endpoint  : GET https://api.supadata.ai/v1/transcript
  - Params    : url=<youtube_url>, lang=en, text=false, mode=native
  - Auth      : x-api-key header (SUPADATA_API_KEY env var)
  - Timeout   : 15 s connect / 30 s read

Response handling:
  HTTP 200  → success; response has { content: [...], lang: str, availableLangs: [...] }
             Each chunk: { text, offset (ms), duration (ms), lang }
             → map to internal TranscriptSegment: { text, start (s), duration (s) }
             Post-check: if response lang != "en" → raise VideoHasNoEnglishCaptions

  HTTP 206  → Supadata signals "Transcript Unavailable" (video has no captions at all)
             → raise VideoHasNoCaptions (TERMINAL — do NOT fallback)

  HTTP 403  → Video restricted / login-required / age-gated
             → raise VideoNotAccessible (TERMINAL)

  HTTP 404  → Video private, removed, or non-existent
             → raise VideoNotAccessible (TERMINAL)

  Any other HTTP error / network error / timeout
             → raise ProviderTemporarilyUnavailable (transient, pipeline may retry)
"""

from __future__ import annotations

import logging
import os
from typing import List, Dict, Any

import httpx

from .base import TranscriptProvider
from .errors import (
    ProviderTemporarilyUnavailable,
    VideoHasNoCaptions,
    VideoHasNoEnglishCaptions,
    VideoNotAccessible,
)

logger = logging.getLogger(__name__)

_SUPADATA_BASE_URL = "https://api.supadata.ai/v1/transcript"
_CONNECT_TIMEOUT = 15.0
_READ_TIMEOUT = 30.0


class ManagedEndpointProvider(TranscriptProvider):
    """
    Supadata-backed transcript provider.
    Always requests lang=en, mode=native. Terminal domain errors are raised
    immediately so pipeline.py knows NOT to fallback to another provider.
    """

    def __init__(self):
        self.api_key = os.environ.get("SUPADATA_API_KEY", "")
        if not self.api_key:
            logger.warning(
                "[supadata] SUPADATA_API_KEY not set — provider will raise on every call"
            )

    async def fetch(self, video_id: str, language: str) -> List[Dict[str, Any]]:
        """
        Fetch an English transcript from Supadata for the given video_id.
        The `language` parameter is accepted for interface compatibility but
        is always overridden to "en" per product spec.
        """
        if not self.api_key:
            raise ProviderTemporarilyUnavailable(
                "SUPADATA_API_KEY is not configured", provider="supadata"
            )

        youtube_url = f"https://www.youtube.com/watch?v={video_id}"
        params = {
            "url": youtube_url,
            "lang": "en",
            "text": "false",
            "mode": "native",
        }
        headers = {"x-api-key": self.api_key}

        logger.info("[supadata] Fetching transcript for video_id=%s", video_id)

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(_READ_TIMEOUT, connect=_CONNECT_TIMEOUT)
            ) as client:
                response = await client.get(
                    _SUPADATA_BASE_URL, params=params, headers=headers
                )
        except httpx.TimeoutException as exc:
            raise ProviderTemporarilyUnavailable(
                f"Supadata request timed out: {exc}", provider="supadata"
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderTemporarilyUnavailable(
                f"Network error reaching Supadata: {exc}", provider="supadata"
            ) from exc

        # ── HTTP-level error mapping ──────────────────────────────────────────
        if response.status_code == 206:
            # Supadata's explicit "transcript unavailable" signal
            logger.warning(
                "[supadata] HTTP 206 — video %s has no captions", video_id
            )
            raise VideoHasNoCaptions(
                f"Supadata confirmed: video {video_id} has no captions (HTTP 206)",
                provider="supadata",
            )

        if response.status_code == 403:
            logger.warning(
                "[supadata] HTTP 403 — video %s is restricted or login-required",
                video_id,
            )
            raise VideoNotAccessible(
                f"Video {video_id} is restricted or login-required (HTTP 403)",
                provider="supadata",
            )

        if response.status_code == 404:
            logger.warning(
                "[supadata] HTTP 404 — video %s not found or private", video_id
            )
            raise VideoNotAccessible(
                f"Video {video_id} not found or is private (HTTP 404)",
                provider="supadata",
            )

        if response.status_code != 200:
            logger.error(
                "[supadata] Unexpected HTTP %d for video %s: %s",
                response.status_code,
                video_id,
                response.text[:200],
            )
            raise ProviderTemporarilyUnavailable(
                f"Supadata returned HTTP {response.status_code}", provider="supadata"
            )

        # ── Parse response ────────────────────────────────────────────────────
        try:
            data = response.json()
        except Exception as exc:
            raise ProviderTemporarilyUnavailable(
                f"Failed to parse Supadata JSON response: {exc}", provider="supadata"
            ) from exc

        # Post-check: ensure the returned transcript is actually English.
        # Supadata may return the first available language instead of failing.
        returned_lang = (data.get("lang") or "").lower().strip()
        if returned_lang and returned_lang != "en":
            logger.warning(
                "[supadata] Requested lang=en but got lang=%s for video %s",
                returned_lang,
                video_id,
            )
            raise VideoHasNoEnglishCaptions(
                f"Video {video_id} has captions but not in English (got: {returned_lang})",
                provider="supadata",
            )

        chunks = data.get("content", [])
        if not chunks:
            logger.warning(
                "[supadata] Empty content array for video %s despite HTTP 200",
                video_id,
            )
            raise VideoHasNoCaptions(
                f"Supadata returned empty content for video {video_id}",
                provider="supadata",
            )

        # ── Map to internal TranscriptSegment schema ──────────────────────────
        # Supadata offset/duration are in milliseconds; we convert to seconds.
        segments: List[Dict[str, Any]] = []
        for chunk in chunks:
            try:
                segments.append(
                    {
                        "text": chunk["text"],
                        "start": chunk["offset"] / 1000.0,
                        "duration": chunk["duration"] / 1000.0,
                    }
                )
            except (KeyError, TypeError) as exc:
                logger.warning(
                    "[supadata] Skipping malformed chunk for video %s: %s — %s",
                    video_id,
                    chunk,
                    exc,
                )

        if not segments:
            raise VideoHasNoCaptions(
                f"Supadata returned only malformed chunks for video {video_id}",
                provider="supadata",
            )

        logger.info(
            "[supadata] OK — %d segments fetched for video %s", len(segments), video_id
        )
        return segments
