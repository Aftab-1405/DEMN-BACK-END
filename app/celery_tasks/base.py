"""Shared utilities for Celery tasks."""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone

from celery import Task
from celery.utils.log import get_task_logger
from sqlalchemy import func, update

from app.extensions import get_redis_client
from app.models import User, db
from app.services.cache_invalidation_service import invalidate_cache

logger = get_task_logger(__name__)

# Force unbuffered output for immediate console logging
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def logger_print(*args, **kwargs):
    """Print with immediate flush for Celery worker output."""
    print(*args, **kwargs)
    sys.stdout.flush()


class TaskLock:
    """Redis-based distributed lock to prevent concurrent task processing."""

    def __init__(self, lock_key: str, timeout: int = 300):
        self.lock_key = f"lock:{lock_key}"
        self.timeout = timeout
        self.lock_acquired = False

    def __enter__(self):
        redis_client = get_redis_client()

        self.lock_acquired = redis_client.set(
            self.lock_key,
            "locked",
            nx=True,
            ex=self.timeout,
        )

        if self.lock_acquired:
            logger_print(f"🔒 [LOCK ACQUIRED] {self.lock_key}")
            return True
        logger_print(f"⏸️  [LOCK DENIED] {self.lock_key} - Already being processed")
        return False

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.lock_acquired:
            redis_client = get_redis_client()
            redis_client.delete(self.lock_key)
            logger_print(f"🔓 [LOCK RELEASED] {self.lock_key}")
        return False


def create_celery_workflow_logger(task_id: str):
    """Create a workflow logger for Celery tasks."""

    task_logger = logging.getLogger(f"celery.task.{task_id[:8]}")

    class CeleryWorkflowLogger:
        def __init__(self, task_id: str):
            self.task_id = task_id
            self.start_times: dict[str, datetime] = {}

        def log(self, stage: str, message: str, **kwargs):
            icons = {
                "celery_receive": "📥",
                "db_query": "💾",
                "redis_get": "📖",
                "redis_set": "📝",
                "ai_processing": "🤖",
                "celery_end": "🏁",
            }
            icon = icons.get(stage, "✅")
            log_msg = f"{icon} [Task:{self.task_id[:8]}] {message}"
            if "duration_ms" in kwargs:
                log_msg += f" ({kwargs['duration_ms']}ms)"

            logger_print(log_msg)
            task_logger.info(log_msg)

        def start_timer(self, operation: str):
            self.start_times[operation] = datetime.now(timezone.utc)

        def end_timer(self, operation: str) -> float | None:
            if operation in self.start_times:
                duration = (
                    datetime.now(timezone.utc) - self.start_times[operation]
                ).total_seconds() * 1000
                del self.start_times[operation]
                return round(duration, 2)
            return None

    return CeleryWorkflowLogger(task_id)


class DatabaseTask(Task):
    """Base task that manages Flask app context for Celery workers."""

    _flask_app = None

    @property
    def flask_app(self):
        if self._flask_app is None:
            from app import create_app

            self._flask_app = create_app(os.getenv("FLASK_ENV", "development"))
        return self._flask_app

    def __call__(self, *args, **kwargs):
        with self.flask_app.app_context():
            return self.run(*args, **kwargs)


def cleanup_rejected_post(post):
    """Delete a rejected post and keep counters/cache consistent."""
    try:
        db.session.execute(
            update(User)
            .where(User.id == post.user_id)
            .values(
                posts_count=func.greatest(func.coalesce(User.posts_count, 0) - 1, 0)
            )
        )
        db.session.delete(post)
        db.session.commit()
        invalidate_cache(model="Post", operation="delete", instance=post)
        logger_print(f"🧹 Deleted post #{post.id} after moderation rejection")
    except Exception as cleanup_err:  # pragma: no cover - defensive
        db.session.rollback()
        logger_print(f"⚠️  Failed to cleanup rejected post #{post.id}: {cleanup_err}")


def cleanup_rejected_reel(reel):
    """Delete a rejected reel and keep counters/cache consistent."""
    try:
        db.session.execute(
            update(User)
            .where(User.id == reel.user_id)
            .values(
                posts_count=func.greatest(func.coalesce(User.posts_count, 0) - 1, 0)
            )
        )
        db.session.delete(reel)
        db.session.commit()
        invalidate_cache(model="Reel", operation="delete", instance=reel)
        logger_print(f"🧹 Deleted reel #{reel.id} after moderation rejection")
    except Exception as cleanup_err:  # pragma: no cover - defensive
        db.session.rollback()
        logger_print(f"⚠️  Failed to cleanup rejected reel #{reel.id}: {cleanup_err}")
