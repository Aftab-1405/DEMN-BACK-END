"""Celery task for generating AI-powered comment suggestions."""

from __future__ import annotations

from celery_app import celery_app

from app.extensions import cache, get_redis_client
from app.models import Post, Reel
from app.modules.content.suggestions import (
    get_default_comment_suggestions,
    get_suggestion_service,
)
from app.utils.cache_keys import comment_suggestions_cache_key

from .base import DatabaseTask, create_celery_workflow_logger, logger_print

PROCESSING_TTL_SECONDS = 300
CACHE_TTL_SECONDS = 3600


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    ignore_result=False,
    name="app.tasks.generate_comment_suggestions_task",
)
def generate_comment_suggestions_task(
    self, content_id: int, content_type: str = "post"
):
    """Generate suggestions for posts or reels and cache the result."""

    wf_logger = create_celery_workflow_logger(self.request.id)
    redis_client = get_redis_client()
    cache_key = comment_suggestions_cache_key(content_id, content_type)
    processing_key = f"{cache_key}:processing"
    task_id_key = f"{cache_key}:task"

    logger_print("")
    logger_print("=" * 80)
    logger_print("🤖 CELERY TASK: generate_comment_suggestions_task")
    logger_print(f"   Task ID: {self.request.id}")
    logger_print(f"   Content ID: {content_id}")
    logger_print(f"   Content Type: {content_type}")
    logger_print("=" * 80)

    wf_logger.start_timer("total_task")

    if content_type not in {"post", "reel"}:
        logger_print(f"⚠️  Unsupported content type for suggestions: {content_type}")
        return {"success": False, "error": "Unsupported content type"}

    model = Post if content_type == "post" else Reel
    try:
        content = model.query.get(content_id)
        if not content:
            logger_print(f"⚠️  Content #{content_id} ({content_type}) not found")
            return {
                "success": False,
                "error": f"{content_type.capitalize()} not found",
            }

        wf_logger.log("db_query", f"Loaded {content_type} #{content_id}")

        service = get_suggestion_service()
        if not service:
            wf_logger.log("error", "Suggestion service unavailable; using defaults")
            suggestions = get_default_comment_suggestions(content_type)
        else:
            caption = getattr(content, "caption", "") or ""
            wf_logger.start_timer("ai_call")
            suggestions = service.generate_suggestions(
                content_caption=caption,
                content_type=content_type,
            )
            wf_logger.log(
                "ai_processing",
                f"AI suggestions generated ({len(suggestions)} items)",
                duration_ms=wf_logger.end_timer("ai_call"),
            )

        cache.set(cache_key, {"suggestions": suggestions}, timeout=CACHE_TTL_SECONDS)
        wf_logger.log("celery_end", "Suggestions cached successfully")
        wf_logger.end_timer("total_task")

        logger_print("🏁 Comment suggestions task complete")
        logger_print("=" * 80)

        return {"success": True, "suggestions": suggestions}
    except Exception as exc:  # pragma: no cover - defensive logging
        wf_logger.log("error", f"Failed to build suggestions: {exc}")
        logger_print(f"❌ Comment suggestion task failed: {exc}")
        return {"success": False, "error": str(exc)}
    finally:
        redis_client.delete(processing_key)
        redis_client.delete(task_id_key)
