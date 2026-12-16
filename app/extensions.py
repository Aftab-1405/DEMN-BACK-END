"""Shared extension objects. The application factory binds these once per app."""

from flask_caching import Cache
from flask_compress import Compress
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
# Initialize extensions (but don't bind to app yet)
cache = Cache()
compress = Compress()
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[],  # Will be set in create_app based on config
    storage_uri=None,  # Will be set in create_app
)


# Redis client accessor (uses centralized connection pool)
def get_redis_client():
    """
    Get Redis client from centralized connection pool.

    This function provides backward compatibility while using the new
    centralized Redis manager with connection pooling.
    """
    from app.utils.redis_manager import get_redis_client_for_celery

    return get_redis_client_for_celery("app")


class _LazyRedisClient:
    """
    Lazy proxy for Redis client that defers initialization until first use.
    This allows module-level imports like `from app import redis_client` to work
    while still using the centralized connection pool.
    """

    _client = None

    def __getattr__(self, name):
        if _LazyRedisClient._client is None:
            _LazyRedisClient._client = get_redis_client()
        return getattr(_LazyRedisClient._client, name)

    def __bool__(self):
        """Allow `if redis_client:` checks to work."""
        try:
            if _LazyRedisClient._client is None:
                _LazyRedisClient._client = get_redis_client()
            return True
        except Exception:
            return False


# Module-level redis_client for backward compatibility with existing imports
# Usage: `from app import redis_client` then `redis_client.get(key)`
redis_client = _LazyRedisClient()


# Helper function to get rate limit from config
def get_rate_limit(limit_key):
    """Get rate limit from current app config"""
    from flask import current_app

    return lambda: current_app.config.get(limit_key, "100 per hour")
