"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. REDIS FLOW: Step 1/4 → init_app() - Initialize connection pools for 4 Redis databases
  2. REDIS FLOW: Step 2/4 → _create_pool() - Create connection pool with max_connections=50
  3. REDIS FLOW: Step 3/4 → get_client() - Get Redis client from pool (thread-safe)
  4. REDIS FLOW: Step 4/4 → get_redis_client_for_celery() - Lazy init for Celery workers
═══════════════════════════════════════════════════════════
"""

import logging
import os

import redis
from redis import ConnectionPool

logger = logging.getLogger(__name__)

# Connection pool settings
POOL_MAX_CONNECTIONS = 50  # Maximum connections per pool
SOCKET_TIMEOUT = 5  # Socket timeout for operations
SOCKET_CONNECT_TIMEOUT = 5  # Connection timeout


class RedisManager:
    """
    Centralized Redis connection pool manager.

    Manages separate connection pools for different Redis databases:
    - Celery (DB 0): Celery broker and result backend
    - App cache (DB 1): General application caching
    - Processing status (DB 2): SSE pub/sub for real-time updates
    - Rate limiting (DB 3): API rate limiting (Gemini, Flask-Limiter)
    """

    def __init__(self):
        self._pools: dict[str, ConnectionPool] = {}
        self._clients: dict[str, redis.Redis] = {}
        self._initialized = False

    def init_app(self, app) -> None:
        # ─── REDIS FLOW: Step 1/4 ─── Initialize 4 connection pools (DB 0-3) from Flask config
        redis_url = app.config.get("REDIS_URL", "redis://localhost:6379/1")
        processing_status_url = app.config.get(
            "PROCESSING_STATUS_REDIS_URL", "redis://localhost:6379/2"
        )
        celery_url = app.config.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
        ratelimit_url = app.config.get(
            "RATELIMIT_STORAGE_URL", "redis://localhost:6379/3"
        )

        # ─── REDIS FLOW: Pool Creation ─── DB 0=Celery, DB 1=App cache, DB 2=SSE pub/sub, DB 3=Rate limit
        self._create_pool("app", redis_url)
        self._create_pool("processing_status", processing_status_url)
        self._create_pool("celery", celery_url)
        self._create_pool("ratelimit", ratelimit_url)

        self._initialized = True

        logger.info("[REDIS MANAGER] ✅ Connection pools initialized (4 databases):")
        logger.info(
            f"  📦 App cache pool (DB 1): max {POOL_MAX_CONNECTIONS} connections"
        )
        logger.info(
            f"  📦 Processing status pool (DB 2): max {POOL_MAX_CONNECTIONS} connections"
        )
        logger.info(f"  📦 Celery pool (DB 0): max {POOL_MAX_CONNECTIONS} connections")
        logger.info(
            f"  📦 Rate limit pool (DB 3): max {POOL_MAX_CONNECTIONS} connections"
        )

    def _create_pool(self, name: str, url: str) -> None:
        # ─── REDIS FLOW: Step 2/4 ─── Create connection pool (max 50 connections, 5s timeouts)
        pool = ConnectionPool.from_url(
            url,
            max_connections=POOL_MAX_CONNECTIONS,
            socket_timeout=SOCKET_TIMEOUT,
            socket_connect_timeout=SOCKET_CONNECT_TIMEOUT,
            decode_responses=True,
        )
        self._pools[name] = pool
        self._clients[name] = redis.Redis(connection_pool=pool)

    def get_client(self, pool_name: str = "app") -> redis.Redis:
        # ─── REDIS FLOW: Step 3/4 ─── Get Redis client from pool (thread-safe, connection reuse)
        if not self._initialized:
            raise RuntimeError("Redis manager not initialized. Call init_app() first.")

        if pool_name not in self._clients:
            raise ValueError(f"Unknown Redis pool: {pool_name}")

        return self._clients[pool_name]

    def get_app_client(self) -> redis.Redis:
        """Get Redis client for app cache (DB 1)."""
        return self.get_client("app")

    def get_processing_status_client(self) -> redis.Redis:
        """Get Redis client for processing status pub/sub (DB 2)."""
        return self.get_client("processing_status")

    def get_celery_client(self) -> redis.Redis:
        """Get Redis client for Celery operations (DB 0)."""
        return self.get_client("celery")

    def get_ratelimit_client(self) -> redis.Redis:
        """Get Redis client for rate limiting (DB 3)."""
        return self.get_client("ratelimit")

    def health_check(self) -> dict:
        """
        Perform health check on all Redis connections.

        Returns:
            dict: Health status for each pool
        """
        results = {}
        for name, client in self._clients.items():
            try:
                client.ping()
                pool = self._pools[name]
                results[name] = {
                    "status": "ok",
                    "connections_in_use": pool._in_use_connections
                    if hasattr(pool, "_in_use_connections")
                    else "unknown",
                    "max_connections": POOL_MAX_CONNECTIONS,
                }
            except Exception as e:
                results[name] = {
                    "status": "error",
                    "error": str(e),
                }
        return results

    def close_all(self) -> None:
        """Close all connection pools gracefully."""
        for name, pool in self._pools.items():
            try:
                pool.disconnect()
                logger.info(f"[REDIS MANAGER] Closed pool: {name}")
            except Exception as e:
                logger.error(f"[REDIS MANAGER] Error closing pool {name}: {e}")

        self._pools.clear()
        self._clients.clear()
        self._initialized = False


# Global Redis manager instance
redis_manager = RedisManager()


def get_redis_manager() -> RedisManager:
    """Get the global Redis manager instance."""
    return redis_manager


# Convenience functions for getting clients (maintains backward compatibility)
def get_app_redis_client() -> redis.Redis:
    """
    Get Redis client for app cache operations.
    Works in Flask context after init_app() is called.
    """
    return redis_manager.get_app_client()


def get_processing_status_redis_client() -> redis.Redis:
    """
    Get Redis client for processing status pub/sub.
    Works in Flask context after init_app() is called.
    """
    return redis_manager.get_processing_status_client()


def get_celery_redis_client() -> redis.Redis:
    """
    Get Redis client for Celery operations.
    Works in Flask context after init_app() is called.
    """
    return redis_manager.get_celery_client()


def get_ratelimit_redis_client() -> redis.Redis:
    """
    Get Redis client for rate limiting operations.
    Works in Flask context after init_app() is called.
    """
    return redis_manager.get_ratelimit_client()


# For Celery workers (outside Flask context), create clients lazily
_celery_context_clients: dict[str, redis.Redis] = {}
_celery_context_pools: dict[str, ConnectionPool] = {}


def _get_celery_context_client(pool_name: str, url: str) -> redis.Redis:
    """
    Get or create a Redis client for use in Celery workers (outside Flask context).
    Uses lazy initialization with connection pooling.

    Args:
        pool_name: Pool identifier
        url: Redis URL

    Returns:
        Redis client instance
    """
    if pool_name not in _celery_context_clients:
        pool = ConnectionPool.from_url(
            url,
            max_connections=POOL_MAX_CONNECTIONS,
            socket_timeout=SOCKET_TIMEOUT,
            socket_connect_timeout=SOCKET_CONNECT_TIMEOUT,
            decode_responses=True,
        )
        _celery_context_pools[pool_name] = pool
        _celery_context_clients[pool_name] = redis.Redis(connection_pool=pool)
        logger.info(f"[REDIS MANAGER] Created Celery context pool: {pool_name}")

    return _celery_context_clients[pool_name]


def get_redis_client_for_celery(pool_name: str = "app") -> redis.Redis:
    # ─── REDIS FLOW: Step 4/4 ─── Get Redis client for Celery workers (lazy init, works outside Flask context)
    try:
        from flask import current_app

        if current_app:
            return redis_manager.get_client(pool_name)
    except RuntimeError:
        pass

    from config import Config

    url_map = {
        "app": os.getenv("REDIS_URL", Config.REDIS_URL),
        "processing_status": os.getenv(
            "PROCESSING_STATUS_REDIS_URL", Config.PROCESSING_STATUS_REDIS_URL
        ),
        "celery": os.getenv("CELERY_BROKER_URL", Config.CELERY_BROKER_URL),
        "ratelimit": os.getenv("RATELIMIT_STORAGE_URL", Config.RATELIMIT_STORAGE_URL),
    }

    if pool_name not in url_map:
        raise ValueError(f"Unknown Redis pool: {pool_name}")

    return _get_celery_context_client(pool_name, url_map[pool_name])
