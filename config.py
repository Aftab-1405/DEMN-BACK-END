"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. CONFIG FLOW → Load environment variables, set defaults for all services
  2. DATABASE FLOW → SQLAlchemy connection pool configuration (pool_size=20, max_overflow=10)
  3. REDIS FLOW   → Redis URLs for 4 databases (Celery, App cache, SSE pub/sub, Rate limit)
  4. CELERY FLOW  → Task routing, retry config, beat schedule
  5. AUTH FLOW    → JWT token expiry (15min access, 7day refresh)
  6. GEMINI API FLOW → API key, max output tokens configuration
═══════════════════════════════════════════════════════════
"""

import os
from datetime import timedelta


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")

    # CORS Configuration
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*").split(",")

    # ─── DATABASE FLOW: Connection Setup ─── Parse DATABASE_URL, fix postgres:// → postgresql:// for SQLAlchemy
    _db_url = os.getenv("DATABASE_URL", "sqlite:///demn.db")

    if _db_url and _db_url.startswith("postgres://"):
        _db_url = _db_url.replace("postgres://", "postgresql://", 1)

    SQLALCHEMY_DATABASE_URI = _db_url

    # ─── DATABASE FLOW: Connection Pool ─── Configure pool (size=20, overflow=10, pre-ping enabled for cloud DBs)
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_timeout": 30,
        "pool_size": 20,
        "max_overflow": 10,
        "pool_reset_on_return": "commit",
    }

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # auto detects the optional PostgreSQL migration once per application.
    AI_SEARCH_BACKEND = os.getenv("AI_SEARCH_BACKEND", "auto").strip().lower()

    # ─── AUTH FLOW: JWT Configuration ─── Access token (15min), refresh token (7 days), query param for SSE
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "jwt-secret-key-change-in-production")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=15)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=7)
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_QUERY_STRING_NAME = "token"

    # ─── GEMINI API FLOW: Configuration ─── API key and max output tokens for Gemini API calls
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "8192"))

    # Upload Configuration - SINGLE SOURCE OF TRUTH
    UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), "app", "static", "uploads")
    # MAX_CONTENT_LENGTH sets Flask's global upload limit (use video limit as max since it's larger)
    MAX_CONTENT_LENGTH = (
        20 * 1024 * 1024
    )  # 20MB max file size (matches MAX_VIDEO_UPLOAD_MB)

    # Image upload limits and types
    MAX_IMAGE_UPLOAD_MB = 5  # Maximum image size in MB
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

    # Video upload limits and types
    MAX_VIDEO_UPLOAD_MB = 20  # Maximum video size in MB
    ALLOWED_VIDEO_EXTENSIONS = {"mp4", "mov", "avi", "webm"}

    # URL path length limits (industry standard: 2048 for browser/SEO compatibility)
    # Ensures compatibility with all browsers and search engine crawlers
    MAX_URL_PATH_LENGTH = 2048

    # Fact-checking Configuration
    ENABLE_FACT_CHECKING = os.getenv("ENABLE_FACT_CHECKING", "true").lower() == "true"
    FACT_CHECK_TIMEOUT = int(os.getenv("FACT_CHECK_TIMEOUT", "30"))  # seconds

    # Logging Configuration
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    LOG_FORMAT = os.getenv("LOG_FORMAT", "colored")  # 'colored' or 'json'

    # ─── REDIS FLOW: Database URLs ─── 4 separate Redis databases (DB 0=Celery, 1=App cache, 2=SSE pub/sub, 3=Rate limit)
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/1")

    # ─── CELERY FLOW: Broker/Backend ─── Redis DB 0 for task queue and result storage
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
    CELERY_RESULT_BACKEND = os.getenv(
        "CELERY_RESULT_BACKEND", "redis://localhost:6379/0"
    )

    PROCESSING_STATUS_REDIS_URL = os.getenv(
        "PROCESSING_STATUS_REDIS_URL", "redis://localhost:6379/2"
    )
    CELERY_TASK_SERIALIZER = "json"
    CELERY_RESULT_SERIALIZER = "json"
    CELERY_ACCEPT_CONTENT = ["json"]
    CELERY_TIMEZONE = "UTC"
    CELERY_ENABLE_UTC = True
    CELERY_TASK_TRACK_STARTED = True
    CELERY_TASK_TIME_LIMIT = 300  # 5 minutes max per task
    CELERY_TASK_SOFT_TIME_LIMIT = 240  # 4 minutes soft limit
    CELERY_TASK_ACKS_LATE = True
    CELERY_WORKER_PREFETCH_MULTIPLIER = 1
    # ─── CELERY FLOW: Result Expiration ─── Auto-expire task results after 1 hour to prevent Redis accumulation
    CELERY_RESULT_EXPIRES = int(os.getenv("CELERY_RESULT_EXPIRES", 3600))

    # Caching Configuration (Database 1 - same as REDIS_URL)
    CACHE_TYPE = "redis"
    CACHE_REDIS_URL = os.getenv("CACHE_REDIS_URL", "redis://localhost:6379/1")
    CACHE_DEFAULT_TIMEOUT = 300  # 5 minutes default cache timeout
    CACHE_KEY_PREFIX = "india_"
    CACHE_OPTIONS = {"decode_responses": True}  # Consistent with redis_manager

    # Rate Limiting Configuration (Database 3)
    RATELIMIT_STORAGE_URL = os.getenv(
        "RATELIMIT_STORAGE_URL", "redis://localhost:6379/3"
    )
    RATELIMIT_STRATEGY = "fixed-window"
    RATELIMIT_HEADERS_ENABLED = True  # Send rate limit info in headers

    # Default rate limits (overridden in environment-specific configs)
    RATELIMIT_DEFAULT = "100 per hour"
    RATELIMIT_REGISTRATION = "5 per hour"
    RATELIMIT_LOGIN = "10 per minute"
    RATELIMIT_AUTH_ME = "60 per minute"  # Get current user - frequently accessed
    RATELIMIT_AUTH_PROFILE = "30 per hour"  # Update profile - less frequent
    RATELIMIT_AUTH_PASSWORD_REQUIREMENTS = "120 per hour"  # noqa: S105
    RATELIMIT_POST_CREATION = "20 per hour"
    RATELIMIT_POST_DELETION = (
        "15 per hour"  # More restrictive than creation since it's destructive
    )
    RATELIMIT_COMMENT_CREATION = (
        "60 per hour"  # Comments are lighter weight, allow more frequent creation
    )
    RATELIMIT_COMMENT_DELETION = "50 per hour"  # Comment deletion - slightly more restrictive than creation since it's destructive
    RATELIMIT_COMMENT_LOOKUP = (
        "120 per hour"  # Get comments - frequently accessed endpoint
    )
    RATELIMIT_COMMENT_SUGGESTIONS = "60 per hour"  # Comment suggestions - uses AI API, moderate limit to control costs
    RATELIMIT_LIKE_ACTIONS = "120 per hour"  # Like/unlike actions - allow frequent interactions while preventing spam
    RATELIMIT_REEL_CREATION = "20 per hour"
    RATELIMIT_REEL_DELETION = "15 per hour"  # Reel deletion - more restrictive than creation since it's destructive
    RATELIMIT_REELS_FEED = (
        "120 per hour"  # Get reels feed - frequently accessed endpoint
    )
    RATELIMIT_REEL_LOOKUP = (
        "200 per hour"  # Get single reel - frequently accessed endpoint
    )
    RATELIMIT_FACT_CHECK = "30 per hour"
    RATELIMIT_NOTIFICATIONS = "120 per hour"
    RATELIMIT_NOTIFICATION_MUTATIONS = "60 per hour"
    RATELIMIT_NOTIFICATION_STREAM = "10 per minute"
    RATELIMIT_ANALYTICS = "30 per minute"
    RATELIMIT_PRE_PROCESS = "30 per hour"
    RATELIMIT_STATUS_CHECK = "60 per hour"
    RATELIMIT_PROFILE_PICTURE = "10 per hour"
    RATELIMIT_USER_PROFILE = (
        "120 per hour"  # Get user profile - frequently accessed endpoint
    )
    RATELIMIT_USER_POSTS = (
        "120 per hour"  # Get user posts - frequently accessed endpoint
    )
    RATELIMIT_USER_REELS = (
        "120 per hour"  # Get user reels - frequently accessed endpoint
    )
    RATELIMIT_POSTS_FEED = (
        "120 per hour"  # Get posts feed - frequently accessed endpoint
    )
    RATELIMIT_POST_LOOKUP = (
        "200 per hour"  # Get single post - frequently accessed endpoint
    )
    RATELIMIT_SOCIAL_ACTIONS = "60 per hour"
    RATELIMIT_SOCIAL_FEED = "120 per hour"
    RATELIMIT_SOCIAL_LOOKUPS = "200 per hour"
    RATELIMIT_AI_SEARCH = "20 per hour"


class DevelopmentConfig(Config):
    """Development configuration"""

    DEBUG = True
    CORS_ORIGINS = ["*"]  # Allow all origins in development

    # Much higher rate limits for development
    RATELIMIT_DEFAULT = "1000 per hour"
    RATELIMIT_REGISTRATION = "100 per hour"
    RATELIMIT_LOGIN = "100 per minute"
    RATELIMIT_AUTH_ME = "300 per minute"  # Development: Higher limit for testing
    RATELIMIT_AUTH_PROFILE = "200 per hour"  # Development: Higher limit for testing
    RATELIMIT_AUTH_PASSWORD_REQUIREMENTS = "1000 per hour"  # noqa: S105
    RATELIMIT_POST_CREATION = "200 per hour"
    RATELIMIT_REEL_CREATION = "200 per hour"
    RATELIMIT_REEL_DELETION = "150 per hour"  # Development: Higher limit for testing
    RATELIMIT_REELS_FEED = "1000 per hour"  # Development: Higher limit for testing
    RATELIMIT_REEL_LOOKUP = "1000 per hour"  # Development: Higher limit for testing
    RATELIMIT_FACT_CHECK = "300 per hour"
    RATELIMIT_NOTIFICATIONS = "500 per hour"
    RATELIMIT_NOTIFICATION_MUTATIONS = "300 per hour"
    RATELIMIT_NOTIFICATION_STREAM = "60 per minute"
    RATELIMIT_ANALYTICS = "200 per minute"
    RATELIMIT_PRE_PROCESS = "200 per hour"
    RATELIMIT_STATUS_CHECK = "500 per hour"
    RATELIMIT_PROFILE_PICTURE = "100 per hour"
    RATELIMIT_USER_PROFILE = "1000 per hour"  # Development: Higher limit for testing
    RATELIMIT_USER_POSTS = "1000 per hour"  # Development: Higher limit for testing
    RATELIMIT_USER_REELS = "1000 per hour"  # Development: Higher limit for testing
    RATELIMIT_POST_LOOKUP = "1000 per hour"  # Development: Higher limit for testing
    RATELIMIT_SOCIAL_ACTIONS = "500 per hour"
    RATELIMIT_SOCIAL_FEED = "1000 per hour"
    RATELIMIT_SOCIAL_LOOKUPS = "1000 per hour"
    RATELIMIT_AI_SEARCH = "200 per hour"


class ProductionConfig(Config):
    """Production configuration"""

    DEBUG = False

    # SECURITY: CORS origins MUST be explicitly set in production
    # NEVER use '*' with credentials enabled - this will cause CSRF vulnerabilities
    # Priority: 1) CORS_ORIGINS env var if set, 2) fallback to known Vercel domains
    _cors_env = os.getenv("CORS_ORIGINS", "")
    CORS_ORIGINS = (
        [origin.strip() for origin in _cors_env.split(",") if origin.strip()]
        if _cors_env
        else [
            # Pre-production Vercel domains
            "https://demn-frontend-pre-prod.vercel.app",
            "https://demn-frontend-pre-prod-git-main-aftab-1405s-projects.vercel.app",
            "https://demn-frontend-pre-prod-40ao7vxzc-aftab-1405s-projects.vercel.app",
        ]
    )

    # Security: Enforce secret keys are set in production
    def __init__(self):
        super().__init__()
        if self.SECRET_KEY == "dev-secret-key-change-in-production":  # noqa: S105
            raise ValueError("SECRET_KEY must be set in production environment")
        if self.JWT_SECRET_KEY == "jwt-secret-key-change-in-production":  # noqa: S105
            raise ValueError("JWT_SECRET_KEY must be set in production environment")


config = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
