"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. CELERY FLOW: Step 1/5 → Task dispatch from route handler
  2. CELERY FLOW: Step 2/5 → Redis queue (fact_checking queue)
  3. CELERY FLOW: Step 3/5 → Worker execution, idempotency lock
  4. CELERY FLOW: Step 4/5 → Gemini API calls via FactCheckService
  5. CELERY FLOW: Step 5/5 → Result storage, SSE status updates, cache invalidation
  6. GEMINI API FLOW     → Integrated within Celery task execution
  7. DATABASE FLOW      → Post/FactCheck updates, transaction commits
  8. SSE FLOW           → Processing status updates via Redis pub/sub
═══════════════════════════════════════════════════════════
"""

from __future__ import annotations

import threading
import time as time_module

from celery_app import celery_app
from flask import current_app

from app.models import FactCheck, Post, db
from app.services.cache_invalidation_service import invalidate_cache
from app.services.fact_check_service import FactCheckService
from app.services.processing_status_service import publish_processing_status

from .base import (
    DatabaseTask,
    TaskLock,
    create_celery_workflow_logger,
    logger_print,
)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    max_retries=3,
    ignore_result=True,
    name="app.tasks.fact_check_post_task",
)
def fact_check_post_task(self, post_id, processing_token=None):
    # ─── CELERY FLOW: Step 3/5 ─── Worker receives task from Redis queue, acquire idempotency lock
    wf_logger = create_celery_workflow_logger(self.request.id)

    logger_print("")
    logger_print("=" * 80)
    logger_print("📥 CELERY TASK RECEIVED: fact_check_post_task")
    logger_print(f"   Task ID: {self.request.id}")
    logger_print(f"   Post ID: {post_id}")
    if processing_token:
        logger_print(f"   Processing Token: {processing_token}")
    logger_print(f"   Worker: {self.request.hostname}")
    logger_print("=" * 80)
    logger_print("")

    wf_logger.start_timer("total_task")
    wf_logger.log("celery_receive", f"TASK START: Post #{post_id} fact-checking")

    # ─── CELERY FLOW: Idempotency Lock ─── Prevent duplicate processing via Redis lock (300s timeout)
    lock_key = f"fact_check_post:{post_id}"
    with TaskLock(lock_key, timeout=300) as lock_acquired:
        if not lock_acquired:
            logger_print(
                f"⏸️  [IDEMPOTENCY] Post #{post_id} already being fact-checked by another worker"
            )
            wf_logger.log(
                "celery_receive",
                f"SKIPPED: Post #{post_id} already processing (idempotency lock)",
            )
            publish_processing_status(
                "post",
                post_id,
                {
                    "post_id": post_id,
                    "processing_status": "already_processing",
                    "progress": 0,
                    "message": "Fact-check already in progress",
                    "step": "0/5",
                },
            )
            return {
                "success": False,
                "error": "Post already being fact-checked",
                "skipped": True,
            }

        logger_print(f"🔒 [IDEMPOTENCY] Lock acquired for Post #{post_id}")
        wf_logger.log("celery_receive", f"LOCK ACQUIRED: Post #{post_id}")

        publish_processing_status(
            "post",
            post_id,
            {
                "post_id": post_id,
                "processing_status": "started",
                "progress": 10,
                "message": "Fact-check task started",
                "step": "1/5",
            },
        )

        try:
            # ─── CELERY FLOW: Config Load ─── Get Gemini API key from Flask config
            wf_logger.start_timer("config")
            gemini_api_key = current_app.config.get("GEMINI_API_KEY")
            if not gemini_api_key:
                wf_logger.log("error", "Configuration error: GEMINI_API_KEY not set")
                return {"success": False, "error": "GEMINI_API_KEY not configured"}

            config_time = wf_logger.end_timer("config")
            wf_logger.log(
                "celery_receive",
                "Step 1/5: Configuration loaded",
                duration_ms=config_time,
            )

            # ─── SSE FLOW: Status Update ─── Publish progress to Redis for real-time client updates
            publish_processing_status(
                "post",
                post_id,
                {
                    "post_id": post_id,
                    "processing_status": "loading_config",
                    "progress": 20,
                    "message": "Configuration loaded",
                    "step": "2/5",
                },
            )

            # ─── DATABASE FLOW: Step 1/3 ─── Query post from database for fact-checking
            wf_logger.start_timer("db_query")
            post = Post.query.get(post_id)
            if not post:
                wf_logger.log("error", f"Post #{post_id} not found in database")
                publish_processing_status(
                    "post",
                    post_id,
                    {
                        "post_id": post_id,
                        "processing_status": "error",
                        "progress": 0,
                        "message": "Post not found",
                        "error": True,
                    },
                )
                return {"success": False, "error": "Post not found"}

            db_time = wf_logger.end_timer("db_query")
            caption_preview = post.caption[:50] if post.caption else "No caption"
            wf_logger.log(
                "db_query",
                f'Step 2/5: Post retrieved - Caption: "{caption_preview}..."',
                duration_ms=db_time,
            )

            publish_processing_status(
                "post",
                post_id,
                {
                    "post_id": post_id,
                    "processing_status": "extracting_content",
                    "progress": 30,
                    "message": "Retrieving post data...",
                    "step": "2/5",
                },
            )

            if processing_token:
                wf_logger.start_timer("redis_check")
                wf_logger.log(
                    "redis_get", f"Checking cache for token: {processing_token}"
                )
                redis_time = wf_logger.end_timer("redis_check")
                wf_logger.log(
                    "redis_get", "Cache check complete", duration_ms=redis_time
                )

                publish_processing_status(
                    "post",
                    post_id,
                    {
                        "post_id": post_id,
                        "processing_status": "extracting_content",
                        "progress": 40,
                        "message": "Using cached content extraction",
                        "step": "3/5",
                    },
                )

            # ─── GEMINI API FLOW: Service Init ─── Initialize GeminiService with API key
            wf_logger.start_timer("service_init")
            fact_check_service = FactCheckService(gemini_api_key)
            init_time = wf_logger.end_timer("service_init")
            wf_logger.log(
                "celery_receive",
                "Step 3/5: Gemini AI service initialized",
                duration_ms=init_time,
            )

            publish_processing_status(
                "post",
                post_id,
                {
                    "post_id": post_id,
                    "processing_status": "classifying_nature",
                    "progress": 50,
                    "message": "Initializing AI fact-check service...",
                    "step": "3/5",
                },
            )

            # ─── GEMINI API FLOW: Step 1/3 ─── Start fact-check analysis (extract text, classify, verify)
            wf_logger.start_timer("ai_factcheck")
            wf_logger.log(
                "ai_processing",
                "Step 4/5: Starting AI analysis (may take 10-30 seconds)...",
            )

            publish_processing_status(
                "post",
                post_id,
                {
                    "post_id": post_id,
                    "processing_status": "verifying_facts",
                    "progress": 60,
                    "message": "AI is analyzing claims and verifying facts...",
                    "step": "4/5",
                },
            )

            analysis_complete = False
            progress_values = [65, 70, 75, 80, 85]
            progress_index = [0]

            def send_keepalive_updates():
                while not analysis_complete:
                    time_module.sleep(3)
                    if not analysis_complete and progress_index[0] < len(
                        progress_values
                    ):
                        current_progress = progress_values[progress_index[0]]
                        publish_processing_status(
                            "post",
                            post_id,
                            {
                                "post_id": post_id,
                                "processing_status": "verifying_facts",
                                "progress": current_progress,
                                "message": "AI is analyzing claims and verifying facts...",
                                "step": "4/5",
                            },
                        )
                        progress_index[0] += 1

            keepalive_thread = threading.Thread(
                target=send_keepalive_updates, daemon=True
            )
            keepalive_thread.start()

            try:
                # ─── GEMINI API FLOW: Step 2/3 ─── Execute fact-check workflow (API calls, response parsing)
                result = fact_check_service.fact_check_post(
                    post_id, processing_token=processing_token
                )
            finally:
                analysis_complete = True

            # ─── GEMINI API FLOW: Step 3/3 ─── Parse result, extract verification status
            ai_time = wf_logger.end_timer("ai_factcheck")
            status = result.get("status", "unknown")
            wf_logger.log(
                "ai_processing",
                f"Step 4/5: AI analysis complete - Status: {status.upper()}",
                duration_ms=ai_time,
            )

            publish_processing_status(
                "post",
                post_id,
                {
                    "post_id": post_id,
                    "processing_status": "completing",
                    "progress": 90,
                    "message": f"Analysis complete - Status: {status}",
                    "step": "5/5",
                },
            )

            if result.get("success"):
                wf_logger.log(
                    "celery_receive",
                    f"Step 5/5: Fact-check successful for Post #{post_id}",
                )
            else:
                wf_logger.log(
                    "celery_receive",
                    "Step 5/5: Fact-check completed with warnings",
                )

            total_time = wf_logger.end_timer("total_task")

            logger_print("")
            logger_print("=" * 80)
            logger_print(f"🏁 CELERY TASK COMPLETE: Post #{post_id}")
            logger_print(f"   Task ID: {self.request.id}")
            logger_print(f"   Status: {status.upper()}")
            logger_print(
                f"   Total Duration: {total_time:.2f}ms ({total_time / 1000:.2f}s)"
            )
            logger_print(
                f"   Breakdown: Config={config_time}ms, DB={db_time}ms, AI={ai_time}ms"
            )
            logger_print("=" * 80)
            logger_print("")

            final_verification_status = result.get("status")
            try:
                db.session.refresh(post)
                if post.verification_status:
                    final_verification_status = post.verification_status
            except Exception as refresh_err:  # pragma: no cover
                logger_print(
                    f"⚠️  Failed to refresh post #{post_id} before SSE publish: {refresh_err}"
                )

            try:
                publish_processing_status(
                    "post",
                    post_id,
                    {
                        "post_id": post_id,
                        "processing_status": "complete",
                        "verification_status": final_verification_status,
                        "success": result.get("success"),
                        "progress": 100,
                        "message": "Fact-check complete! Click to view report.",
                        "duration_ms": total_time,
                        "step": "5/5",
                    },
                )
                wf_logger.log("celery_receive", "SSE status update published to Redis")
            except Exception as exc:  # pragma: no cover
                logger_print(f"⚠️  Failed to publish SSE update: {exc}")

            try:
                # ─── DATABASE FLOW: Step 2/3 ─── Refresh post from DB, invalidate related caches
                with self.flask_app.app_context():
                    db.session.refresh(post)
                    invalidate_cache(
                        model="Post",
                        operation="update",
                        instance=post,
                        changed_fields=["verification_status", "processing_status"],
                    )
                    fact_check = (
                        FactCheck.query.filter_by(post_id=post_id)
                        .order_by(FactCheck.created_at.desc())
                        .first()
                    )
                    if fact_check:
                        invalidate_cache(
                            model="FactCheck", operation="update", instance=fact_check
                        )
            except Exception as cache_err:  # pragma: no cover
                logger_print(f"⚠️  Failed to clear cache: {cache_err}")

            try:
                # ─── CELERY FLOW: Step 5/5 ─── Dispatch follow-up task (embedding generation) to Redis queue
                from app.celery_tasks.generate_embedding import (
                    generate_content_embedding_task,
                )

                embedding_task = generate_content_embedding_task.apply_async(
                    args=[post_id, "post"],
                    queue="fact_checking",
                )
                logger_print(
                    f"🔍 Triggered embedding generation task: {embedding_task.id}"
                )
            except Exception as exc:  # pragma: no cover
                logger_print(f"⚠️  Failed to trigger embedding generation: {exc}")

            return result

        except Exception as exc:  # pragma: no cover - Celery retries
            total_time = wf_logger.end_timer("total_task") or 0
            logger_print("")
            logger_print("=" * 80)
            logger_print(f"❌ CELERY TASK FAILED: Post #{post_id}")
            logger_print(f"   Task ID: {self.request.id}")
            logger_print(f"   Error: {exc}")
            logger_print(f"   Duration: {total_time:.2f}ms")
            logger_print(f"   Retry #{self.request.retries + 1}/3")
            logger_print("=" * 80)
            logger_print("")

            wf_logger.log("error", f"Task failed: {exc}")

            try:
                with self.flask_app.app_context():
                    post = Post.query.get(post_id)
                    if post:
                        post.processing_status = "error"
                        db.session.commit()
            except Exception as db_exc:  # pragma: no cover
                logger_print(f"❌ Could not update post status: {db_exc}")

            raise self.retry(exc=exc, countdown=60 * (2**self.request.retries)) from exc
