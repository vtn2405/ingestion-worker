"""
providers/errors.py — Domain-level exceptions for the ingestion pipeline.

These errors allow pipeline.py to distinguish:
  - Transient provider failures (safe to fallback to next provider)
  - Permanent content-level failures (must stop and report to UI)

UI error codes (for frontend to display appropriate messages):
  PROVIDER_TEMPORARILY_UNAVAILABLE  — retry later, not user's fault
  VIDEO_HAS_NO_CAPTIONS             — video exists but has zero subtitles
  VIDEO_HAS_NO_ENGLISH_CAPTIONS     — has captions but not in English
  VIDEO_NOT_ACCESSIBLE              — video private, restricted, or removed
"""


class TranscriptDomainError(Exception):
    """
    Base class for all domain-level transcript errors.
    Subclasses carry a stable `code` string for the frontend.
    """
    code: str = "TRANSCRIPT_ERROR"

    def __init__(self, message: str, provider: str = "unknown"):
        super().__init__(message)
        self.provider = provider


# ── Transient errors (pipeline MAY try next provider) ─────────────────────────

class ProviderTemporarilyUnavailable(TranscriptDomainError):
    """
    Provider is reachable but is rejecting requests due to rate-limiting,
    IP block, network error, or temporary cloud block.
    Pipeline should fall back to the next provider.
    """
    code = "PROVIDER_TEMPORARILY_UNAVAILABLE"


# ── Terminal errors (pipeline MUST stop and propagate) ────────────────────────

class VideoHasNoCaptions(TranscriptDomainError):
    """
    The video exists and is accessible, but has no captions in any language.
    Supadata signals this via HTTP 206. No fallback will help.
    """
    code = "VIDEO_HAS_NO_CAPTIONS"


class VideoHasNoEnglishCaptions(TranscriptDomainError):
    """
    The video has captions, but NOT in English.
    Raised when Supadata returns a non-English transcript even though
    we requested lang=en (Supadata may return the first available language
    instead of failing).
    """
    code = "VIDEO_HAS_NO_ENGLISH_CAPTIONS"


class VideoNotAccessible(TranscriptDomainError):
    """
    The video is private, removed, age-restricted, or geo-blocked.
    Supadata signals this via HTTP 403 or 404. No fallback will help.
    """
    code = "VIDEO_NOT_ACCESSIBLE"
