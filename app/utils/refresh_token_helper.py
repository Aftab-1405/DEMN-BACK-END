"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. AUTH FLOW: Step 1/4 → create_refresh_token() - Generate token, store in DB (7 day expiry)
  2. AUTH FLOW: Step 2/4 → validate_refresh_token() - Check DB, verify not revoked/expired
  3. AUTH FLOW: Step 3/4 → revoke_refresh_token() - Mark token as revoked in DB
  4. AUTH FLOW: Step 4/4 → revoke_all_user_tokens() - Bulk revocation (password change)
  5. DATABASE FLOW      → RefreshToken CRUD operations, transaction commits
═══════════════════════════════════════════════════════════
"""

import logging
import secrets
from datetime import datetime, timezone

from app.models import RefreshToken, User, db

logger = logging.getLogger(__name__)


def generate_refresh_token() -> str:
    """
    Generate a cryptographically secure random refresh token.

    Returns:
        str: A secure random token string
    """
    return secrets.token_urlsafe(32)  # 32 bytes = 43 characters URL-safe


def create_refresh_token(
    user_id: int, device_info: str = None, ip_address: str = None
) -> RefreshToken:
    # ─── AUTH FLOW: Step 1/4 ─── Generate cryptographically secure token, store in DB with 7-day expiry
    user = User.query.get(user_id)
    if not user:
        raise ValueError(f"User with ID {user_id} not found")

    token = generate_refresh_token()

    from flask import current_app

    expires_delta = current_app.config.get("JWT_REFRESH_TOKEN_EXPIRES")
    expires_at = datetime.now(timezone.utc) + expires_delta

    # ─── DATABASE FLOW: Step 1/2 ─── Create RefreshToken record, add to session
    refresh_token = RefreshToken(
        user_id=user_id,
        token=token,
        expires_at=expires_at,
        device_info=device_info,
        ip_address=ip_address,
    )

    db.session.add(refresh_token)
    # ─── DATABASE FLOW: Step 2/2 ─── Commit transaction to persist token
    db.session.commit()

    logger.info(f"[REFRESH TOKEN] Created refresh token for user {user_id}")
    return refresh_token


def validate_refresh_token(token: str) -> RefreshToken | None:
    # ─── AUTH FLOW: Step 2/4 ─── Query DB for token, verify not revoked/expired
    if not token:
        return None

    # ─── DATABASE FLOW ─── Query RefreshToken table by token string
    refresh_token = RefreshToken.query.filter_by(token=token).first()

    if not refresh_token:
        logger.debug("[REFRESH TOKEN] Token not found in database")
        return None

    if refresh_token.is_revoked():
        logger.warning(f"[REFRESH TOKEN] Token {token[:10]}... is revoked")
        return None

    if refresh_token.is_expired():
        logger.debug(f"[REFRESH TOKEN] Token {token[:10]}... is expired")
        # ─── DATABASE FLOW ─── Clean up expired token, commit deletion
        db.session.delete(refresh_token)
        db.session.commit()
        return None

    return refresh_token


def revoke_refresh_token(token: str) -> bool:
    # ─── AUTH FLOW: Step 3/4 ─── Mark refresh token as revoked in DB (sets revoked_at timestamp)
    refresh_token = RefreshToken.query.filter_by(token=token).first()

    if not refresh_token:
        return False

    if refresh_token.is_revoked():
        return True

    refresh_token.revoke()
    # ─── DATABASE FLOW ─── Commit revocation update to DB
    db.session.commit()

    logger.info(f"[REFRESH TOKEN] Revoked token for user {refresh_token.user_id}")
    return True


def revoke_all_user_tokens(user_id: int) -> int:
    """
    Revoke all refresh tokens for a user (e.g., on password change).

    Args:
        user_id: The user ID to revoke all tokens for

    Returns:
        int: Number of tokens revoked
    """
    tokens = RefreshToken.query.filter_by(user_id=user_id, revoked_at=None).all()

    count = 0
    for token in tokens:
        if not token.is_revoked():
            token.revoke()
            count += 1

    if count > 0:
        db.session.commit()
        logger.info(f"[REFRESH TOKEN] Revoked {count} tokens for user {user_id}")

    return count


def cleanup_expired_tokens() -> int:
    """
    Clean up expired refresh tokens from database.

    This can be called periodically (e.g., via Celery task) to keep the database clean.

    Returns:
        int: Number of tokens deleted
    """
    now = datetime.now(timezone.utc)
    expired_tokens = RefreshToken.query.filter(RefreshToken.expires_at < now).all()

    count = len(expired_tokens)
    for token in expired_tokens:
        db.session.delete(token)

    if count > 0:
        db.session.commit()
        logger.info(f"[REFRESH TOKEN] Cleaned up {count} expired tokens")

    return count
