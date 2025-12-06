import json
from typing import Any

from app.utils.cache_keys import processing_token_cache_key


class ProcessingTokenError(Exception):
    """Raised when a processing token cannot be used safely."""


def fetch_processing_payload(redis_client: Any, token: str) -> dict[str, Any] | None:
    """Return the cached payload for a processing token, if it exists."""
    cached = redis_client.get(processing_token_cache_key(token))
    if not cached:
        return None

    try:
        return json.loads(cached)
    except json.JSONDecodeError as exc:
        raise ProcessingTokenError("Processing token payload is corrupted") from exc


def validate_processing_payload(
    payload: dict[str, Any],
    *,
    user_id: int,
    file_hash: str,
    expected_content_type: str,
) -> str | None:
    """Validate that the payload matches the uploader and uploaded binary."""
    if not payload.get("moderation_passed"):
        return "Content moderation did not pass for this token"

    stored_user_id = payload.get("user_id")
    if stored_user_id is None:
        return "Processing token is missing uploader binding"

    if int(stored_user_id) != int(user_id):
        return "Processing token does not belong to this user"

    stored_hash = payload.get("file_hash")
    if not stored_hash:
        return "Processing token is missing file fingerprint"

    if stored_hash != file_hash:
        return "Uploaded file does not match the pre-processed file"

    stored_type = payload.get("content_type")
    if stored_type != expected_content_type:
        return f"Processing token is for {stored_type or 'unknown'} content"

    return None


def bind_processing_token(
    redis_client: Any,
    token: str,
    *,
    content_type: str,
    content_id: int,
    payload: dict[str, Any],
) -> str:
    """Rename the token to a content-scoped key and mark it as consumed."""
    old_key = processing_token_cache_key(token)
    new_token = f"{content_type}:{content_id}"
    new_key = processing_token_cache_key(new_token)

    updated_payload = dict(payload)
    updated_payload.update(
        {
            "consumed": True,
            "bound_content_type": content_type,
            "bound_content_id": content_id,
        }
    )

    ttl = redis_client.ttl(old_key)
    if ttl == -2:
        raise ProcessingTokenError("Processing token expired before it could be bound")

    # Remove the token atomically—if another request already consumed it, abort.
    deleted = redis_client.delete(old_key)
    if deleted == 0:
        raise ProcessingTokenError("Processing token was already consumed")

    redis_client.set(new_key, json.dumps(updated_payload))
    if ttl and ttl > 0:
        redis_client.expire(new_key, ttl)
    else:
        redis_client.expire(new_key, 600)

    return new_token
