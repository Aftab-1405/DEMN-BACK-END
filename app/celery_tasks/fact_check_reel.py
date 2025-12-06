"""Celery task that fact-checks reels."""

from __future__ import annotations

from datetime import datetime, timezone

from celery_app import celery_app
from flask import current_app

from app.models import FactCheck, Reel, db
from app.services.cache_invalidation_service import invalidate_cache
from app.services.fact_check_service import FactCheckService
from app.services.processing_status_service import publish_processing_status

from .base import DatabaseTask, TaskLock, logger_print


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    max_retries=3,
    ignore_result=True,
    name="app.tasks.fact_check_reel_task",
)
def fact_check_reel_task(self, reel_id, processing_token=None):
    """Fact-check a reel and push SSE updates."""

    start_time = datetime.now(timezone.utc)

    logger_print("")
    logger_print("=" * 60)
    logger_print(f"🎥 CELERY TASK STARTED - Reel #{reel_id} Fact-Check")
    if processing_token:
        logger_print(f"   CACHE TOKEN: {processing_token}")
    logger_print("=" * 60)

    # Acquire idempotency lock to prevent duplicate processing
    lock_key = f"fact_check_reel:{reel_id}"
    with TaskLock(lock_key, timeout=300) as lock_acquired:
        if not lock_acquired:
            logger_print(
                f"⏸️  [IDEMPOTENCY] Reel #{reel_id} already being fact-checked by another worker"
            )
            publish_processing_status(
                "reel",
                reel_id,
                {
                    "reel_id": reel_id,
                    "processing_status": "already_processing",
                    "progress": 0,
                    "message": "Fact-check already in progress",
                },
            )
            return {
                "success": False,
                "error": "Reel already being fact-checked",
                "skipped": True,
            }

        logger_print(f"🔒 [IDEMPOTENCY] Lock acquired for Reel #{reel_id}")

        try:
            gemini_api_key = current_app.config.get("GEMINI_API_KEY")
            if not gemini_api_key:
                logger_print("❌ GEMINI_API_KEY not configured")
                return {"success": False, "error": "GEMINI_API_KEY not configured"}

            logger_print("✅ Step 1/5: Configuration loaded")

            reel = Reel.query.get(reel_id)
            if not reel:
                logger_print(f"❌ Reel #{reel_id} not found in database")
                return {"success": False, "error": "Reel not found"}

            logger_print("✅ Step 2/5: Reel retrieved from database")
            logger_print(f"   🎬 Video: {reel.video_url}")
            caption_preview = reel.caption[:50] if reel.caption else "No caption"
            logger_print(f"   📝 Caption: {caption_preview}...")

            logger_print("⏳ Step 3/5: Initializing Gemini AI fact-check service...")
            fact_check_service = FactCheckService(gemini_api_key)
            logger_print("✅ Step 3/5: Fact-check service initialized")

            logger_print("⏳ Step 4/5: Starting fact-check analysis...")
            logger_print("   🔍 This may take 30-60 seconds for video analysis...")

            result = fact_check_service.fact_check_reel(
                reel_id, processing_token=processing_token
            )

            logger_print("✅ Step 4/5: Fact-check analysis complete")

            status = result.get("status", "unknown")
            logger_print(f"   📊 Verification Status: {status.upper()}")

            if result.get("success"):
                logger_print(f"✅ Step 5/5: Reel #{reel_id} fact-check successful")
            else:
                logger_print(
                    f"⚠️  Step 5/5: Reel #{reel_id} fact-check completed with warnings"
                )

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger_print("")
            logger_print("=" * 60)
            logger_print(f"✅ CELERY TASK COMPLETE - Reel #{reel_id}")
            logger_print(f"   Status: {status.upper()}")
            logger_print(f"   Duration: {duration:.2f} seconds")
            logger_print("=" * 60)
            logger_print("")

            final_reel_verification_status = result.get("status")
            try:
                db.session.refresh(reel)
                if reel.verification_status:
                    final_reel_verification_status = reel.verification_status
            except Exception as refresh_err:  # pragma: no cover
                logger_print(
                    f"⚠️  Failed to refresh reel #{reel_id} before SSE publish: {refresh_err}"
                )

            try:
                publish_processing_status(
                    "reel",
                    reel_id,
                    {
                        "reel_id": reel_id,
                        "processing_status": "complete",
                        "verification_status": final_reel_verification_status,
                        "success": result.get("success"),
                    },
                )
                logger_print("✅ SSE status update published to Redis")
            except Exception as exc:  # pragma: no cover
                logger_print(f"⚠️  Failed to publish SSE update: {exc}")

            try:
                with self.flask_app.app_context():
                    db.session.refresh(reel)
                    invalidate_cache(
                        model="Reel",
                        operation="update",
                        instance=reel,
                        changed_fields=["verification_status", "processing_status"],
                    )
                    fact_check = (
                        FactCheck.query.filter_by(reel_id=reel_id)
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
                from app.celery_tasks.generate_embedding import (
                    generate_content_embedding_task,
                )

                embedding_task = generate_content_embedding_task.apply_async(
                    args=[reel_id, "reel"],
                    queue="fact_checking",
                )
                logger_print(
                    f"🔍 Triggered embedding generation task: {embedding_task.id}"
                )
            except Exception as exc:  # pragma: no cover
                logger_print(f"⚠️  Failed to trigger embedding generation: {exc}")

            return result

        except Exception as exc:  # pragma: no cover - Celery retries
            duration = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger_print("")
            logger_print("=" * 60)
            logger_print(f"❌ CELERY TASK FAILED - Reel #{reel_id}")
            logger_print(f"   Error: {exc}")
            logger_print(f"   Duration: {duration:.2f} seconds")
            logger_print(f"   Retry #{self.request.retries + 1}/3")
            logger_print("=" * 60)
            logger_print("")

            try:
                with self.flask_app.app_context():
                    reel = Reel.query.get(reel_id)
                    if reel:
                        reel.processing_status = "error"
                        db.session.commit()
            except Exception as db_exc:  # pragma: no cover
                logger_print(f"❌ Could not update reel status: {db_exc}")

            raise self.retry(exc=exc, countdown=60 * (2**self.request.retries)) from exc
