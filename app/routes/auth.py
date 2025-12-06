"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. AUTH FLOW: Step 1/4 → register() - User registration, password validation
  2. AUTH FLOW: Step 2/4 → login() - Credential validation, account lockout
  3. AUTH FLOW: Step 3/4 → refresh() - Refresh token validation, new access token
  4. AUTH FLOW: Step 4/4 → logout() - Refresh token revocation
  5. AUTH FLOW: Helper   → get_current_user() - JWT validation, user lookup
═══════════════════════════════════════════════════════════
"""

import logging
import re
from datetime import datetime, timedelta, timezone

from app import cache, get_rate_limit, limiter, redis_client
from app.middleware.security import sanitize_request_data
from app.models import User, db
from app.utils.refresh_token_helper import (
    create_refresh_token,
    revoke_refresh_token,
    validate_refresh_token,
)
from flask import Blueprint, jsonify, request
from flask_jwt_extended import create_access_token, get_jwt_identity, jwt_required
from sqlalchemy.exc import IntegrityError

logger = logging.getLogger(__name__)
auth_bp = Blueprint("auth", __name__)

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


@auth_bp.route("/register", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_REGISTRATION"))
def register():
    # ─── AUTH FLOW: Step 1/4 ─── Validate input, check duplicates, create user + tokens
    data = sanitize_request_data(request.get_json() or {})

    required_fields = ["username", "email", "password"]
    if not all(field in data for field in required_fields):
        return jsonify({"error": "Missing required fields"}), 400

    username = str(data["username"]).strip()
    email = str(data["email"]).strip()
    password = str(data["password"])

    if len(username) < 3 or len(username) > 30:
        return jsonify({"error": "Username must be 3-30 characters"}), 400

    if not re.match(r"^[a-zA-Z0-9_]+$", username):
        return jsonify(
            {"error": "Username can only contain letters, numbers, and underscores"}
        ), 400

    is_valid, error_message = validate_password_strength(password)
    if not is_valid:
        return jsonify(
            {
                "error": error_message,
                "requirements": {
                    "min_length": PASSWORD_REQUIREMENTS["min_length"],
                    "require_uppercase": PASSWORD_REQUIREMENTS["require_uppercase"],
                    "require_lowercase": PASSWORD_REQUIREMENTS["require_lowercase"],
                    "require_digit": PASSWORD_REQUIREMENTS["require_digit"],
                    "require_special": PASSWORD_REQUIREMENTS["require_special"],
                    "special_chars": PASSWORD_REQUIREMENTS["special_chars"],
                },
            }
        ), 400

    if len(email) > 254:
        return jsonify({"error": "Email is too long"}), 400

    if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
        return jsonify({"error": "Invalid email format"}), 400

    # ─── DATABASE FLOW: Step 1/2 ─── Check for existing username/email to prevent duplicates
    if User.query.filter_by(username=username).first():
        return jsonify({"error": "Username already exists"}), 409

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email already exists"}), 409

    try:
        full_name = str(data.get("full_name", "")).strip()[:100]
        bio = str(data.get("bio", "")).strip()[:150]

        user = User(username=username, email=email, full_name=full_name, bio=bio)
        user.set_password(password)

        # ─── DATABASE FLOW: Step 2/2 ─── Create user record, commit transaction
        db.session.add(user)
        db.session.commit()

        # ─── AUTH FLOW: Token Generation ─── Create JWT access token (15min expiry)
        access_token = create_access_token(identity=str(user.id))

        # ─── AUTH FLOW: Refresh Token Creation ─── Create long-lived refresh token (7 days), store in DB
        device_info = request.headers.get("User-Agent", "")[:255]
        ip_address = request.remote_addr
        refresh_token_obj = create_refresh_token(
            user_id=user.id, device_info=device_info, ip_address=ip_address
        )

        return jsonify(
            {
                "message": "User registered successfully",
                "user": user.to_dict(include_email=True),
                "access_token": access_token,
                "refresh_token": refresh_token_obj.token,
            }
        ), 201

    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "Username or email already exists"}), 409
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Registration failed"}), 500


@auth_bp.route("/login", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LOGIN"))
def login():
    # ─── AUTH FLOW: Step 2/4 ─── Validate credentials, check lockout, generate tokens
    data = sanitize_request_data(request.get_json() or {})

    # Validate required fields
    if not data.get("username") or not data.get("password"):
        return jsonify({"error": "Username and password are required"}), 400

    username = str(data["username"]).strip()

    # ─── AUTH FLOW: Lockout Check ─── Verify account not locked from failed attempts (Redis TTL check)
    is_locked, remaining_time = check_account_locked(username)
    if is_locked:
        minutes = remaining_time // 60
        seconds = remaining_time % 60
        return jsonify(
            {
                "error": f"Account temporarily locked due to too many failed login attempts. Try again in {minutes}m {seconds}s",
                "locked": True,
                "remaining_seconds": remaining_time,
            }
        ), 403

    # ─── DATABASE FLOW: Step 1/2 ─── Query user by username for credential validation
    user = User.query.filter_by(username=username).first()

    if not user or not user.check_password(data["password"]):
        attempts = increment_login_attempts(username)
        remaining_attempts = MAX_LOGIN_ATTEMPTS - attempts

        if remaining_attempts > 0:
            logger.warning(
                f"[SECURITY] Failed login attempt for {username}. Attempts: {attempts}/{MAX_LOGIN_ATTEMPTS}"
            )
            return jsonify(
                {
                    "error": "Invalid username or password",
                    "remaining_attempts": remaining_attempts,
                }
            ), 401
        else:
            logger.warning(
                f"[SECURITY] Account locked for {username} after {attempts} failed attempts"
            )
            return jsonify(
                {
                    "error": f"Account locked due to too many failed attempts. Try again in {LOCKOUT_DURATION_MINUTES} minutes",
                    "locked": True,
                }
            ), 403

    reset_login_attempts(username)

    # ─── AUTH FLOW: Token Generation ─── Create JWT access token (15min expiry)
    access_token = create_access_token(identity=str(user.id))

    # ─── AUTH FLOW: Refresh Token Creation ─── Create refresh token (7 days), store in DB
    device_info = request.headers.get("User-Agent", "")[:255]
    ip_address = request.remote_addr
    refresh_token_obj = create_refresh_token(
        user_id=user.id, device_info=device_info, ip_address=ip_address
    )

    logger.info(f"[AUTH] Successful login for user: {username}")

    return jsonify(
        {
            "message": "Login successful",
            "user": user.to_dict(include_email=True),
            "access_token": access_token,
            "refresh_token": refresh_token_obj.token,
        }
    ), 200


@auth_bp.route("/password-requirements", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_AUTH_PASSWORD_REQUIREMENTS"))
@cache.cached(timeout=3600, key_prefix="auth:password_requirements")
def get_password_requirements():
    """
    Get password requirements for frontend validation display (CACHED)

    Cache TTL: 3600 seconds (1 hour)
    Cache Key: auth:password_requirements
    Note: Static configuration data that rarely changes, no invalidation needed
    """
    return jsonify(
        {
            "requirements": {
                "min_length": PASSWORD_REQUIREMENTS["min_length"],
                "require_uppercase": PASSWORD_REQUIREMENTS["require_uppercase"],
                "require_lowercase": PASSWORD_REQUIREMENTS["require_lowercase"],
                "require_digit": PASSWORD_REQUIREMENTS["require_digit"],
                "require_special": PASSWORD_REQUIREMENTS["require_special"],
                "special_chars": PASSWORD_REQUIREMENTS["special_chars"],
            },
            "username_requirements": {
                "min_length": 3,
                "max_length": 30,  # Industry standard (Instagram: 30)
                "allowed_chars": "Letters, numbers, and underscores only",
                "pattern": "^[a-zA-Z0-9_]+$",
            },
            "email_requirements": {
                "max_length": 254,  # RFC 5321 standard
                "format": "Valid email format required",
            },
        }
    ), 200


def make_auth_me_cache_key():
    """Generate cache key prefix for /api/auth/me endpoint including user_id"""
    user_id = get_jwt_identity()
    if user_id:
        return f"auth:me:{user_id}"
    return "auth:me:anonymous"  # Fallback (shouldn't happen since JWT is required)


@auth_bp.route("/me", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_AUTH_ME"))
@jwt_required()
@cache.cached(timeout=60, key_prefix=make_auth_me_cache_key)
def get_current_user():
    # ─── AUTH FLOW: JWT Validation ─── Extract user_id from JWT, lookup user from DB (cached 60s)
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)

    if not user:
        return jsonify({"error": "User not found"}), 404

    return jsonify({"user": user.to_dict(include_email=True)}), 200


@auth_bp.route("/refresh", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LOGIN"))
def refresh():
    # ─── AUTH FLOW: Step 3/4 ─── Validate refresh token from DB, generate new access token
    data = sanitize_request_data(request.get_json() or {})

    refresh_token = data.get("refresh_token")
    if not refresh_token:
        return jsonify({"error": "Refresh token is required"}), 400

    # ─── AUTH FLOW: Refresh Token Validation ─── Check DB for token, verify not revoked/expired
    refresh_token_obj = validate_refresh_token(refresh_token)
    if not refresh_token_obj:
        logger.warning("[AUTH] Invalid or expired refresh token")
        return jsonify({"error": "Invalid or expired refresh token"}), 401

    # ─── DATABASE FLOW ─── Verify user still exists before issuing new token
    user = User.query.get(refresh_token_obj.user_id)
    if not user:
        logger.warning(
            f"[AUTH] User {refresh_token_obj.user_id} not found for refresh token"
        )
        return jsonify({"error": "User not found"}), 404

    # ─── AUTH FLOW: Token Generation ─── Create new JWT access token (15min expiry)
    access_token = create_access_token(identity=str(user.id))

    logger.info(f"[AUTH] Token refreshed for user: {user.username}")

    return jsonify(
        {
            "access_token": access_token,
            "message": "Token refreshed successfully",
        }
    ), 200


@auth_bp.route("/logout", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LOGIN"))
def logout():
    # ─── AUTH FLOW: Step 4/4 ─── Revoke refresh token in DB, invalidate session
    data = sanitize_request_data(request.get_json() or {})

    refresh_token = data.get("refresh_token")
    if not refresh_token:
        return jsonify({"error": "Refresh token is required"}), 400

    # ─── AUTH FLOW: Token Revocation ─── Mark refresh token as revoked in DB
    revoked = revoke_refresh_token(refresh_token)
    if not revoked:
        logger.debug("[AUTH] Attempted to revoke non-existent token")
        return jsonify({"message": "Logged out successfully"}), 200

    logger.info("[AUTH] User logged out successfully")

    return jsonify({"message": "Logged out successfully"}), 200
