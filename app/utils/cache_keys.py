"""Centralized helpers for cache key and channel generation."""

from __future__ import annotations

COMMENT_SUGGESTIONS_PREFIX = "comment_suggestions"
PROCESSING_TOKEN_PREFIX = "pre_extract"  # noqa: S105 - deterministic Redis prefix
PROCESSING_STATUS_PREFIX = "processing"


def comment_suggestions_cache_key(content_id: int, content_type: str = "post") -> str:
    """Return deterministic cache key for comment suggestion responses."""

    return f"{COMMENT_SUGGESTIONS_PREFIX}:{content_type}:{content_id}"


def processing_token_cache_key(token: str) -> str:
    """Return the Redis key used for a processing/pre-extraction token."""

    return f"{PROCESSING_TOKEN_PREFIX}:{token}"


def processing_status_channel(content_type: str, content_id: int) -> str:
    """Return the pub/sub channel for processing status SSE updates."""

    return f"{PROCESSING_STATUS_PREFIX}:{content_type}:{content_id}"


def processing_token_scan_pattern() -> str:
    """Return the SCAN pattern for locating processing token keys."""

    return f"{PROCESSING_TOKEN_PREFIX}:*"


def processing_status_scan_pattern() -> str:
    """Return the SCAN pattern for processing status keys."""

    return f"{PROCESSING_STATUS_PREFIX}:*"
