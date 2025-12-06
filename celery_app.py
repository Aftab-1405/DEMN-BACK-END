"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. CELERY FLOW: Step 1/5 → make_celery() - Initialize Celery app with Redis broker
  2. CELERY FLOW: Step 2/5 → Task routing configuration (fact_checking/maintenance queues)
  3. CELERY FLOW: Step 3/5 → Beat schedule for periodic tasks
  4. CELERY FLOW: Step 4/5 → Retry configuration for AI tasks
  5. CELERY FLOW: Step 5/5 → Worker logging configuration
═══════════════════════════════════════════════════════════
"""

import os

from celery import Celery
from dotenv import load_dotenv

load_dotenv()


def make_celery(config_name="default"):
    # ─── CELERY FLOW: Step 1/5 ─── Create Celery app with Redis broker/backend URLs
    import ssl

    from config import config as app_config

    # ─── CELERY FLOW: Broker Setup ─── Connect to Redis (DB 0) for task queue and results
    celery = Celery(
        "india_tasks",
        broker=app_config[config_name].CELERY_BROKER_URL,
        backend=app_config[config_name].CELERY_RESULT_BACKEND,
        include=["app.tasks"],
    )

    # ─── CELERY FLOW: SSL Configuration ─── Enable SSL for Upstash Redis (rediss:// URLs)
    broker_use_ssl = None
    redis_backend_use_ssl = None

    # Check if using SSL (rediss://) and configure SSL options
    if app_config[config_name].CELERY_BROKER_URL.startswith("rediss://"):
        broker_use_ssl = {
            "ssl_cert_reqs": ssl.CERT_REQUIRED,
            "ssl_ca_certs": None,  # Use system CA certificates
        }

    if app_config[config_name].CELERY_RESULT_BACKEND.startswith("rediss://"):
        redis_backend_use_ssl = {
            "ssl_cert_reqs": ssl.CERT_REQUIRED,
            "ssl_ca_certs": None,  # Use system CA certificates
        }

    celery.conf.update(
        task_serializer=app_config[config_name].CELERY_TASK_SERIALIZER,
        result_serializer=app_config[config_name].CELERY_RESULT_SERIALIZER,
        accept_content=app_config[config_name].CELERY_ACCEPT_CONTENT,
        timezone=app_config[config_name].CELERY_TIMEZONE,
        enable_utc=app_config[config_name].CELERY_ENABLE_UTC,
        task_track_started=app_config[config_name].CELERY_TASK_TRACK_STARTED,
        task_time_limit=app_config[config_name].CELERY_TASK_TIME_LIMIT,
        task_soft_time_limit=app_config[config_name].CELERY_TASK_SOFT_TIME_LIMIT,
        task_acks_late=app_config[config_name].CELERY_TASK_ACKS_LATE,
        worker_prefetch_multiplier=app_config[
            config_name
        ].CELERY_WORKER_PREFETCH_MULTIPLIER,
        # Result expiration: Automatically expire task results to prevent Redis accumulation
        result_expires=app_config[config_name].CELERY_RESULT_EXPIRES,
        # SSL configuration for Redis broker and backend
        broker_use_ssl=broker_use_ssl,
        redis_backend_use_ssl=redis_backend_use_ssl,
    )

    # ─── CELERY FLOW: Step 2/5 ─── Route tasks to queues (fact_checking for AI, maintenance for cleanup)
    celery.conf.task_default_queue = "fact_checking"

    celery.conf.task_routes = {
        "app.tasks.fact_check_post_task": {"queue": "fact_checking"},
        "app.tasks.fact_check_reel_task": {"queue": "fact_checking"},
        "app.tasks.pre_extract_content_task": {"queue": "fact_checking"},
        "app.tasks.generate_content_embedding_task": {"queue": "fact_checking"},
        "app.tasks.generate_comment_suggestions_task": {"queue": "fact_checking"},
        "app.tasks.cleanup_old_processing_tasks": {"queue": "maintenance"},
        "app.tasks.cleanup_temp_files": {"queue": "maintenance"},
        "app.tasks.cleanup_redis_cache": {"queue": "maintenance"},
    }

    # ─── CELERY FLOW: Step 4/5 ─── Configure retry policy for AI tasks (3 retries, 60s delay)
    celery.conf.task_annotations = {
        "app.tasks.fact_check_post_task": {
            "max_retries": 3,
            "default_retry_delay": 60,  # Retry after 60 seconds
        },
        "app.tasks.fact_check_reel_task": {
            "max_retries": 3,
            "default_retry_delay": 60,
        },
    }

    # ─── CELERY FLOW: Step 3/5 ─── Schedule periodic tasks (cleanup jobs run hourly/10min intervals)
    celery.conf.beat_schedule = {
        "cleanup-old-processing-tasks": {
            "task": "app.tasks.cleanup_old_processing_tasks",
            "schedule": 3600.0,  # Run every hour
            "options": {"queue": "maintenance"},
        },
        "cleanup-temp-files": {
            "task": "app.tasks.cleanup_temp_files",
            "schedule": 600.0,  # Run every 10 minutes
            "options": {"queue": "maintenance"},
        },
        "cleanup-redis-cache": {
            "task": "app.tasks.cleanup_redis_cache",
            "schedule": 600.0,  # Run every 10 minutes
            "options": {"queue": "maintenance"},
        },
    }

    return celery


# Create Celery instance
celery_app = make_celery(os.getenv("FLASK_ENV", "development"))

# Configure task logging
celery_app.conf.worker_log_format = (
    "[%(asctime)s: %(levelname)s/%(processName)s] %(message)s"
)
celery_app.conf.worker_task_log_format = "[%(asctime)s: %(levelname)s/%(processName)s][%(task_name)s(%(task_id)s)] %(message)s"

# CRITICAL: Prevent Celery from hijacking stdout/stderr
# This ensures print() statements appear in the terminal
celery_app.conf.worker_redirect_stdouts = False
celery_app.conf.worker_redirect_stdouts_level = "INFO"

if __name__ == "__main__":
    celery_app.start()
