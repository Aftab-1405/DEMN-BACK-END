"""Password requirements and login attempts."""

import logging
import re
from datetime import datetime, timedelta, timezone

from app.extensions import redis_client

logger = logging.getLogger(__name__)

# Password requirements configuration
PASSWORD_REQUIREMENTS = {
    "min_length": 8,
    "require_uppercase": True,
    "require_lowercase": True,
    "require_digit": True,
    "require_special": True,
    "special_chars": '!@#$%^&*(),.?":{}|<>-_=+[]\\;/',
}

# Account lockout configuration
MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_DURATION_MINUTES = 15

_local_attempts = {}
_local_lockouts = {}


def _cleanup_local_store(store):
    """Remove expired entries from the in-memory fallback store."""
    now = datetime.now(timezone.utc)
    expired = [user for user, expiry in store.items() if expiry <= now]
    for user in expired:
        store.pop(user, None)


def _cleanup_attempts():
    """Reset stale attempt counters in the fallback store."""
    now = datetime.now(timezone.utc)
    expired_users = []
    for user, data in _local_attempts.items():
        attempts, first_attempt = data
        if (now - first_attempt).total_seconds() > 900:
            expired_users.append(user)
    for user in expired_users:
        _local_attempts.pop(user, None)


def validate_password_strength(password):
    """
    Validate password against security requirements.
    SECURITY: Enforce strong passwords to prevent brute force attacks.

    Returns:
        tuple: (is_valid: bool, error_message: str or None)
    """
    if len(password) < PASSWORD_REQUIREMENTS["min_length"]:
        return (
            False,
            f"Password must be at least {PASSWORD_REQUIREMENTS['min_length']} characters long",
        )

    if PASSWORD_REQUIREMENTS["require_uppercase"] and not re.search(r"[A-Z]", password):
        return False, "Password must contain at least one uppercase letter"

    if PASSWORD_REQUIREMENTS["require_lowercase"] and not re.search(r"[a-z]", password):
        return False, "Password must contain at least one lowercase letter"

    if PASSWORD_REQUIREMENTS["require_digit"] and not re.search(r"\d", password):
        return False, "Password must contain at least one number"

    if PASSWORD_REQUIREMENTS["require_special"]:
        special_pattern = f"[{re.escape(PASSWORD_REQUIREMENTS['special_chars'])}]"
        if not re.search(special_pattern, password):
            return (
                False,
                f"Password must contain at least one special character ({PASSWORD_REQUIREMENTS['special_chars'][:10]}...)",
            )

    return True, None


def get_login_attempts_key(username):
    """Generate Redis key for tracking login attempts."""
    return f"login_attempts:{username}"


def get_lockout_key(username):
    """Generate Redis key for account lockout."""
    return f"account_locked:{username}"


def check_account_locked(username):
    """
    Check if account is locked due to too many failed login attempts.
    SECURITY: Prevents brute force attacks.

    Returns:
        tuple: (is_locked: bool, remaining_time: int in seconds)
    """
    if redis_client:
        lockout_key = get_lockout_key(username)
        ttl = redis_client.ttl(lockout_key)
        if ttl > 0:
            return True, ttl
        return False, 0

    # Fallback to in-memory tracking if Redis is unavailable
    _cleanup_local_store(_local_lockouts)
    expiry = _local_lockouts.get(username)
    if expiry:
        remaining = int((expiry - datetime.now(timezone.utc)).total_seconds())
        if remaining > 0:
            logger.warning(
                f"[SECURITY] Redis unavailable. Enforcing local lockout for {username}"
            )
            return True, remaining
        _local_lockouts.pop(username, None)
    return False, 0


def increment_login_attempts(username):
    """
    Increment failed login attempts and lock account if threshold exceeded.
    SECURITY: Implements account lockout after repeated failures.

    Returns:
        int: Current number of attempts (from Redis if available, otherwise local fallback)
    """
    if redis_client:
        attempts_key = get_login_attempts_key(username)
        attempts = redis_client.incr(attempts_key)

        # Set expiry for attempts counter (reset after 15 minutes)
        if attempts == 1:
            redis_client.expire(attempts_key, 900)  # 15 minutes

        # Lock account if max attempts exceeded (distributed across instances)
        if attempts >= MAX_LOGIN_ATTEMPTS:
            lockout_key = get_lockout_key(username)
            redis_client.setex(lockout_key, LOCKOUT_DURATION_MINUTES * 60, "1")
            logger.warning(
                f"[SECURITY] Account locked for {username} after {attempts} failed attempts"
            )

        # Clear local fallback counter when using Redis
        _local_attempts.pop(username, None)

        # Return the distributed attempt count from Redis
        return attempts

    # Fallback to in-memory tracking if Redis is unavailable
    _cleanup_attempts()
    now = datetime.now(timezone.utc)
    attempts, first_attempt = _local_attempts.get(username, (0, now))
    if (now - first_attempt).total_seconds() > 900:
        attempts = 0
        first_attempt = now

    attempts += 1
    _local_attempts[username] = (attempts, first_attempt)

    if attempts >= MAX_LOGIN_ATTEMPTS:
        _local_lockouts[username] = now + timedelta(minutes=LOCKOUT_DURATION_MINUTES)
        logger.warning(
            f"[SECURITY] Account locked (local fallback) for {username} after {attempts} failed attempts"
        )

    return attempts


def reset_login_attempts(username):
    """Reset login attempts counter after successful login."""
    if redis_client:
        attempts_key = get_login_attempts_key(username)
        redis_client.delete(attempts_key)
    else:
        _local_attempts.pop(username, None)
        _local_lockouts.pop(username, None)
