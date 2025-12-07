"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. APP INITIALIZATION FLOW → create_app(), extension setup
  2. DATABASE FLOW          → Connection pool init, table creation
  3. REDIS FLOW             → Connection pool init (4 databases)
  4. SSE FLOW               → Notification/processing status service init
  5. CELERY FLOW            → Task routing configuration
  6. AUTH FLOW              → JWT manager setup, error handlers
═══════════════════════════════════════════════════════════
"""

import logging
import os
import sys

from config import config
from flask import Flask, jsonify, send_from_directory
from flask_caching import Cache
from flask_compress import Compress
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from app.models import db

# Path to frontend build (used in SERVE_FRONTEND mode)
FRONTEND_DIST = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "frontend", "dist"
)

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


# Maximum JSON request size (10MB)
MAX_JSON_REQUEST_SIZE = 10 * 1024 * 1024


# Helper function to get rate limit from config
def get_rate_limit(limit_key):
    """Get rate limit from current app config"""
    from flask import current_app

    return lambda: current_app.config.get(limit_key, "100 per hour")


def create_app(config_name="default"):
    # ─── APP INITIALIZATION FLOW: Step 1/8 ─── Create Flask app instance, load environment config
    app = Flask(__name__)

    app.config.from_object(config[config_name])

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )

    @app.before_request
    def check_json_size():
        # ─── APP INITIALIZATION FLOW: Request Validation ─── Enforce 10MB JSON payload limit
        from flask import request

        if request.is_json and request.content_length:
            if request.content_length > MAX_JSON_REQUEST_SIZE:
                return jsonify({"error": "Request payload too large"}), 413

    # ─── APP INITIALIZATION FLOW: Security ─── CSRF protection via Origin header validation (OWASP pattern for stateless APIs)
    # Note: This will be set up after CORS configuration to use effective_origins

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    app.logger.setLevel(logging.INFO)

    # ─── APP INITIALIZATION FLOW: Step 2/8 ─── Initialize SQLAlchemy database connection pool
    db.init_app(app)

    # ─── APP INITIALIZATION FLOW: Step 3/8 ─── Initialize Flask-Caching with Redis (DB 1)
    cache.init_app(app)

    # ─── APP INITIALIZATION FLOW: Step 4/8 ─── Initialize gzip compression (exclude SSE streams)
    compress.init_app(app)
    app.config["COMPRESS_MIMETYPES"] = [
        "text/html",
        "text/css",
        "text/xml",
        "application/json",
        "application/javascript",
        "text/javascript",
    ]
    app.logger.info(
        "[OPTIMIZATION] Response compression enabled (SSE streams excluded)"
    )

    # ─── APP INITIALIZATION FLOW: Step 5/8 ─── Initialize rate limiter with Redis storage (DB 3)
    limiter.init_app(app)
    limiter.storage_uri = app.config.get("RATELIMIT_STORAGE_URL")
    limiter._default_limits = [app.config.get("RATELIMIT_DEFAULT")]

    # ─── APP INITIALIZATION FLOW: Step 6/8 ─── Initialize Redis connection pools (4 databases)
    from app.utils.redis_manager import get_app_redis_client, redis_manager

    redis_manager.init_app(app)
    app.extensions["redis_client"] = get_app_redis_client()
    app.extensions["redis_manager"] = redis_manager
    app.logger.info("[REDIS] Initialized Redis connection pools (centralized manager)")

    # ─── APP INITIALIZATION FLOW: Step 7/8 ─── Initialize Gemini API rate limiter (multi-model support, Redis DB 3)
    from app.services.api_rate_limiter import init_rate_limiter
    from app.utils.redis_manager import get_ratelimit_redis_client

    try:
        ratelimit_redis_client = get_ratelimit_redis_client()
        try:
            from app.ai_config.gemini_models import GEMINI_MODELS

            app.logger.info(
                f"[RATE LIMITER] Loading {len(GEMINI_MODELS)} Gemini model configurations..."
            )
            init_rate_limiter(ratelimit_redis_client, GEMINI_MODELS)
            app.logger.info(
                "[RATE LIMITER] ✅ Multi-model API rate limiter initialized successfully (DB 3)"
            )
        except ImportError as ie:
            app.logger.warning(
                f"[RATE LIMITER] Multi-model config not found ({ie}), using single model mode"
            )
            init_rate_limiter(ratelimit_redis_client)
            app.logger.info(
                "[RATE LIMITER] API rate limiter initialized (single model mode, DB 3)"
            )
    except Exception as e:
        app.logger.warning(f"[RATE LIMITER] Failed to initialize rate limiter: {e}")

    # ─── SSE FLOW: Service Init ─── Initialize notification service (Redis pub/sub for real-time delivery)
    from app.services.notification_service import notification_service

    notification_service.init_app(app)

    from app.services.processing_status_service import processing_status_service

    processing_status_service.init_app(app)

    from app.services.content_update_service import content_update_service

    content_update_service.init_app(app)
    app.logger.info(
        "[CONTENT UPDATE SERVICE] Initialized for real-time post/reel updates"
    )

    # ─── APP INITIALIZATION FLOW: Step 8/8 ─── Configure CORS (validate wildcard origins, enable credentials)
    cors_origins = app.config.get("CORS_ORIGINS", ["*"])

    app.logger.info(f"[CORS] Configured origins: {cors_origins}")
    app.logger.info(f"[CORS] DEBUG mode: {app.config.get('DEBUG')}")

    supports_credentials = True
    if "*" in cors_origins:
        if not app.config.get("DEBUG"):
            app.logger.error(
                "[SECURITY] CRITICAL: CORS_ORIGINS cannot be '*' in production when credentials are enabled"
            )
            raise ValueError(
                "CORS_ORIGINS must be explicitly set in production (cannot use wildcard with credentials)"
            )
        else:
            app.logger.warning(
                "[SECURITY] WARNING: Using wildcard CORS origins. Disabling credentials support."
            )
            supports_credentials = False

    # Add Vercel preview URL pattern support for production
    # Flask-CORS supports compiled regex patterns in the origins list
    import re

    # Build effective origins list with regex pattern for Vercel preview URLs
    effective_origins = list(cors_origins)  # Copy the list

    # Add regex pattern for Vercel preview URLs
    # Matches:
    # - Base domains: demn-frontend-pre-prod.vercel.app, demn-frontend.vercel.app
    # - Preview URLs: demn-frontend[-pre-prod](-[a-z0-9]+)*-aftab-1405s-projects.vercel.app
    if not app.config.get("DEBUG"):
        # Pattern 1: Base pre-prod domain (demn-frontend-pre-prod.vercel.app)
        vercel_base_pattern = re.compile(
            r"^https://demn-frontend-pre-prod\.vercel\.app$"
        )
        effective_origins.append(vercel_base_pattern)
        
        # Pattern 2: Preview URLs with deployment hash
        # Matches: demn-frontend[-pre-prod](-[a-z0-9]+)*-aftab-1405s-projects.vercel.app
        vercel_preview_pattern = re.compile(
            r"^https://demn-frontend(-pre-prod)?(-[a-z0-9]+)*-aftab-1405s-projects\.vercel\.app$"
        )
        effective_origins.append(vercel_preview_pattern)
        app.logger.info("[CORS] Added Vercel URL patterns (base + preview URLs with pre-prod support)")
    
    app.logger.info(f"[CORS] Effective origins count: {len(effective_origins)} (includes regex patterns)")

    CORS(
        app,
        resources={
            r"/api/*": {
                "origins": effective_origins,
                "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
                "allow_headers": ["Content-Type", "Authorization"],
                "expose_headers": ["Content-Type", "Authorization"],
                "supports_credentials": supports_credentials,
            }
        },
    )

    # ─── APP INITIALIZATION FLOW: Security ─── CSRF protection via Origin header validation (OWASP pattern for stateless APIs)
    # This runs after CORS is configured so we can use effective_origins
    @app.before_request
    def validate_origin_header():  # NOSONAR
        from flask import request
        from urllib.parse import urlparse

        # Skip validation for OPTIONS (preflight) requests - CORS handles these
        if request.method == "OPTIONS":
            return

        # Only validate state-changing methods on API routes
        if request.method in ["POST", "PUT", "DELETE", "PATCH"]:
            if not request.path.startswith("/api/"):
                return

            # Skip validation in DEBUG mode if wildcard is allowed
            if app.config.get("DEBUG") and "*" in cors_origins:
                return

            origin = request.headers.get("Origin") or request.headers.get("Referer")

            if origin:
                origin_host = urlparse(origin).netloc
                origin_full = origin  # Keep full URL for regex matching

                allowed = False

                # Check against effective_origins (includes regex patterns)
                for allowed_origin in effective_origins:
                    if allowed_origin == "*":
                        allowed = True
                        break

                    # Handle regex patterns (compiled regex objects)
                    if isinstance(allowed_origin, re.Pattern):
                        if allowed_origin.match(origin_full):
                            allowed = True
                            break
                    else:
                        # Handle string origins
                        allowed_host = (
                            urlparse(allowed_origin).netloc
                            if "://" in allowed_origin
                            else allowed_origin
                        )
                        if origin_host == allowed_host:
                            allowed = True
                            break

                if not allowed:
                    app.logger.warning(
                        f"[CSRF] Blocked request from unauthorized origin: {origin}"
                    )
                    return jsonify({"error": "Origin not allowed"}), 403

    # ─── AUTH FLOW: JWT Manager Init ─── Initialize JWT manager, register error handlers
    jwt = JWTManager(app)

    app.logger.info("\n[JWT CONFIG]")
    app.logger.info(f"JWT_SECRET_KEY: {'*' * 20} (hidden)")
    app.logger.debug(f"JWT_TOKEN_LOCATION: {app.config.get('JWT_TOKEN_LOCATION')}")
    app.logger.debug(f"JWT_HEADER_NAME: {app.config.get('JWT_HEADER_NAME')}")
    app.logger.debug(f"JWT_HEADER_TYPE: {app.config.get('JWT_HEADER_TYPE')}")
    app.logger.debug(
        f"JWT_ACCESS_TOKEN_EXPIRES: {app.config.get('JWT_ACCESS_TOKEN_EXPIRES')}"
    )

    @app.before_request
    def log_request_info():
        import logging

        from flask import request

        logger = logging.getLogger(__name__)
        if request.path.startswith("/api/"):
            auth_header = request.headers.get("Authorization", "None")
            logger.debug(f"[REQUEST] {request.method} {request.path}")
            logger.debug(
                f"[AUTH HEADER] {auth_header[:50] if auth_header != 'None' else auth_header}..."
            )

    # ─── AUTH FLOW: Error Handlers ─── JWT validation error callbacks (invalid, expired, revoked, unauthorized)
    @jwt.invalid_token_loader
    def invalid_token_callback(error):
        app.logger.warning(f"[JWT ERROR] Invalid token: {error}")
        return jsonify({"error": "Invalid token", "message": str(error)}), 422

    @jwt.unauthorized_loader
    def unauthorized_callback(error):
        app.logger.warning(f"[JWT ERROR] Unauthorized: {error}")
        return jsonify(
            {"error": "Missing authorization header", "message": str(error)}
        ), 401

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        app.logger.info(
            f"[JWT ERROR] Token expired. Header: {jwt_header}, Payload: {jwt_payload}"
        )
        return jsonify({"error": "Token has expired"}), 401

    @jwt.revoked_token_loader
    def revoked_token_callback(jwt_header, jwt_payload):
        app.logger.warning(
            f"[JWT ERROR] Token revoked. Header: {jwt_header}, Payload: {jwt_payload}"
        )
        return jsonify({"error": "Token has been revoked"}), 401

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(os.path.join(app.config["UPLOAD_FOLDER"], "images"), exist_ok=True)
    os.makedirs(os.path.join(app.config["UPLOAD_FOLDER"], "videos"), exist_ok=True)
    os.makedirs(os.path.join(app.config["UPLOAD_FOLDER"], "profiles"), exist_ok=True)
    os.makedirs(os.path.join(app.config["UPLOAD_FOLDER"], "temp"), exist_ok=True)

    from app.middleware.logging_config import request_id_middleware, setup_logging

    setup_logging(app)
    request_id_middleware(app)

    from app.middleware.security import add_security_headers

    app.after_request(add_security_headers)

    @app.after_request
    def add_performance_headers(response):
        # ─── SSE FLOW: Response Headers ─── Disable buffering/compression for SSE streams (real-time delivery)
        if response.mimetype == "text/event-stream":
            response.headers["Content-Encoding"] = "identity"
            response.headers["X-Accel-Buffering"] = "no"

        response.headers["Connection"] = "keep-alive"

        if "Cache-Control" in response.headers:
            response.headers["Vary"] = "Accept-Encoding, Authorization"

        return response

    # ─── APP INITIALIZATION FLOW: Blueprint Registration ─── Register all route blueprints with /api prefix
    from app.routes.analytics import analytics_bp
    from app.routes.auth import auth_bp
    from app.routes.fact_check import fact_check_bp
    from app.routes.notifications import notifications_bp
    from app.routes.posts import posts_bp
    from app.routes.reels import reels_bp
    from app.routes.social import social_bp
    from app.routes.uploads import uploads_bp
    from app.routes.users import users_bp

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(users_bp, url_prefix="/api/users")
    app.register_blueprint(posts_bp, url_prefix="/api/posts")
    app.register_blueprint(reels_bp, url_prefix="/api/reels")
    app.register_blueprint(social_bp, url_prefix="/api/social")
    app.register_blueprint(fact_check_bp, url_prefix="/api/fact-check")
    app.register_blueprint(analytics_bp, url_prefix="/api/analytics")
    app.register_blueprint(uploads_bp, url_prefix="/api/uploads")
    app.register_blueprint(notifications_bp, url_prefix="/api/notifications")

    # ─── DATABASE FLOW: Table Creation ─── Create all database tables (SQLAlchemy create_all)
    with app.app_context():
        try:
            db.create_all()
            app.logger.info("[DATABASE] Database tables created/verified successfully")
        except Exception as e:
            error_msg = str(e)
            app.logger.error(
                f"[DATABASE] Failed to connect to database during startup: {error_msg}"
            )

            # Check if it's a connection error
            if (
                "could not translate host name" in error_msg
                or "OperationalError" in error_msg
            ):
                app.logger.warning(
                    "[DATABASE] Database hostname resolution failed. Possible causes:"
                )
                app.logger.warning("  1. Database server is down or unreachable")
                app.logger.warning("  2. Network connectivity issue")
                app.logger.warning(
                    "  3. Incorrect DATABASE_URL in environment variables"
                )
                app.logger.warning("  4. DNS resolution problem")
                app.logger.warning(
                    "[DATABASE] App will continue, but database operations will fail until connection is restored"
                )
            else:
                app.logger.warning(
                    "[DATABASE] App will continue, but database operations may fail until connection is restored"
                )

            # Don't crash the app - allow it to start and handle DB errors gracefully
            # The app can still serve static content and show helpful error messages

    @app.route("/api/health")
    def health_check():
        """Overall health check"""
        db_status = "unknown"
        try:
            # Try a simple query to check database connection
            db.session.execute(db.text("SELECT 1"))
            db_status = "connected"
        except Exception as e:
            db_status = f"disconnected: {str(e)[:100]}"

        return {
            "status": "ok" if db_status == "connected" else "degraded",
            "message": "India API is running",
            "database": db_status,
        }

    @app.route("/api/health/database")
    def database_health_check():
        """Check if database is available"""
        try:
            db.session.execute(db.text("SELECT 1"))
            return {
                "status": "ok",
                "message": "Database connection successful",
                "database_url": app.config.get("SQLALCHEMY_DATABASE_URI", "").split(
                    "@"
                )[1]
                if "@" in app.config.get("SQLALCHEMY_DATABASE_URI", "")
                else "hidden",
            }
        except Exception as e:
            error_msg = str(e)
            return {
                "status": "error",
                "message": "Database connection failed",
                "error": error_msg,
                "suggestions": [
                    "Check if database server is running",
                    "Verify DATABASE_URL environment variable",
                    "Check network connectivity",
                    "Verify database credentials",
                ],
            }, 503

    @app.route("/api/health/redis")
    def redis_health_check():
        """Check if Redis is available (uses connection pool)"""
        try:
            # Use centralized Redis manager for health check
            health = redis_manager.health_check()
            all_ok = all(pool["status"] == "ok" for pool in health.values())
            return {
                "status": "ok" if all_ok else "degraded",
                "message": "Redis is running"
                if all_ok
                else "Some Redis pools have issues",
                "pools": health,
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}, 503

    @app.route("/api/health/celery")
    def celery_health_check():
        """Check if Celery workers are running"""
        try:
            from celery_app import celery_app

            inspect = celery_app.control.inspect()
            stats = inspect.stats()
            if stats:
                return {
                    "status": "ok",
                    "message": f"{len(stats)} Celery workers running",
                    "workers": list(stats.keys()),
                }
            else:
                return {"status": "warning", "message": "No Celery workers found"}, 503
        except Exception as e:
            return {"status": "error", "message": str(e)}, 503

    @app.route("/api/health/logging")
    def logging_health_check():
        """Check async logging system health and queue status"""
        try:
            from app.middleware.logging_config import (
                get_logging_stats,
                get_queue_health,
            )

            # Get logging stats
            stats = get_logging_stats()

            # Get queue health
            is_healthy, queue_size, warning = get_queue_health()

            response = {**stats, "queue_healthy": is_healthy, "warning": warning}

            # Return 503 if queue is backing up critically
            if not is_healthy and queue_size > 10000:
                return response, 503
            elif warning:
                return response, 200  # Still return 200 but with warning
            else:
                response["status"] = "ok"
                response["message"] = (
                    f"Async logging healthy (queue: {queue_size} items)"
                )
                return response

        except Exception as e:
            return {"status": "error", "message": str(e)}, 503

    @app.route("/api/health/cors")
    def cors_health_check():
        """Check CORS configuration"""
        try:
            cors_config = {
                "status": "ok",
                "debug_mode": app.config.get("DEBUG", False),
                "cors_origins": cors_origins,
                "effective_origins_count": len(effective_origins),
                "supports_credentials": supports_credentials,
                "note": "This endpoint shows CORS configuration for debugging",
            }
            # Don't expose regex patterns in production for security
            if app.config.get("DEBUG"):
                cors_config["effective_origins"] = [
                    str(origin) if not isinstance(origin, re.Pattern) else f"<regex: {origin.pattern}>"
                    for origin in effective_origins
                ]
            return cors_config
        except Exception as e:
            return {"status": "error", "message": str(e)}, 503

    # Serve frontend static files (only when SERVE_FRONTEND=true)
    # Used for: ngrok sharing, production without separate frontend host
    if os.getenv("SERVE_FRONTEND", "false").lower() == "true":
        app.logger.info("[FRONTEND] Serving frontend from Flask (SERVE_FRONTEND=true)")

        @app.route("/", defaults={"path": ""})
        @app.route("/<path:path>")
        def serve_frontend(path):
            """Serve frontend React app"""
            # Skip API and static routes
            if path.startswith("api/") or path.startswith("static/"):
                return jsonify({"error": "Not found"}), 404

            # Try to serve the requested file
            if path and os.path.exists(os.path.join(FRONTEND_DIST, path)):
                return send_from_directory(FRONTEND_DIST, path)

            # For all other routes, serve index.html (SPA routing)
            return send_from_directory(FRONTEND_DIST, "index.html")

    return app
