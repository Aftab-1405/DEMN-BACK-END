"""Operational endpoints kept outside feature blueprints."""

import re

from app.extensions import db
from app.utils.redis_manager import redis_manager


def register_health_routes(app, cors_origins, effective_origins, supports_credentials):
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
                    str(origin)
                    if not isinstance(origin, re.Pattern)
                    else f"<regex: {origin.pattern}>"
                    for origin in effective_origins
                ]
            return cors_config
        except Exception as e:
            return {"status": "error", "message": str(e)}, 503
