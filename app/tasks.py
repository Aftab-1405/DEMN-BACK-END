"""Compatibility shim that re-exports Celery tasks.

The real implementations now live under ``app.celery_tasks``. Keeping this
module as a thin layer avoids breaking legacy imports such as
``from app.tasks import fact_check_post_task``.
"""

from app.celery_tasks import (  # noqa: F401
    cleanup_old_processing_tasks,
    cleanup_redis_cache,
    cleanup_temp_files,
    fact_check_post_task,
    fact_check_reel_task,
    generate_comment_suggestions_task,
    generate_content_embedding_task,
    pre_extract_content_task,
)

__all__ = [
    "cleanup_old_processing_tasks",
    "cleanup_redis_cache",
    "cleanup_temp_files",
    "generate_comment_suggestions_task",
    "fact_check_post_task",
    "fact_check_reel_task",
    "generate_content_embedding_task",
    "pre_extract_content_task",
]
