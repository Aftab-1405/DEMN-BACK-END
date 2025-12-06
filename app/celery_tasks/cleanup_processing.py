"""Celery task for cleaning up stuck processing items."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from celery_app import celery_app

from app.models import Post, Reel, db

from .base import DatabaseTask, logger


@celery_app.task(
    base=DatabaseTask, ignore_result=True, name="app.tasks.cleanup_old_processing_tasks"
)
def cleanup_old_processing_tasks():
    """Mark posts/reels stuck in processing as error after 30 minutes."""

    logger.info("[CELERY TASK] Running cleanup of old processing tasks")

    try:
        threshold = datetime.now(timezone.utc) - timedelta(minutes=30)

        stuck_posts = Post.query.filter(
            Post.processing_status.in_(
                ["extracting_content", "classifying_nature", "verifying_facts"]
            ),
            Post.created_at < threshold,
        ).all()

        stuck_reels = Reel.query.filter(
            Reel.processing_status.in_(
                ["extracting_content", "classifying_nature", "verifying_facts"]
            ),
            Reel.created_at < threshold,
        ).all()

        for post in stuck_posts:
            logger.warning(f"[CLEANUP] Marking stuck post {post.id} as error")
            post.processing_status = "error"

        for reel in stuck_reels:
            logger.warning(f"[CLEANUP] Marking stuck reel {reel.id} as error")
            reel.processing_status = "error"

        db.session.commit()

        logger.info(
            f"[CLEANUP] Cleaned up {len(stuck_posts)} posts and {len(stuck_reels)} reels"
        )

        return {
            "success": True,
            "posts_cleaned": len(stuck_posts),
            "reels_cleaned": len(stuck_reels),
        }

    except Exception as exc:  # pragma: no cover
        logger.error(f"[CLEANUP] Exception during cleanup: {exc}")
        return {"success": False, "error": str(exc)}
