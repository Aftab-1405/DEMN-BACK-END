"""Celery task for pre-processing uploads before submission."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from celery_app import celery_app
from flask import current_app

from app import get_redis_client
from app.services.content_moderation_service import ContentModerationService
from app.services.gemini_service import GeminiService
from app.utils.cache_keys import processing_token_cache_key
from app.utils.file_validation import compute_file_sha256

from .base import DatabaseTask, logger_print

# Progress tracking constants for pre-extraction task
PROGRESS_INITIALIZING = 10
PROGRESS_STARTING_ANALYSIS = 25
PROGRESS_EXTRACTION_COMPLETE = 50
PROGRESS_MODERATION_COMPLETE = 60
PROGRESS_VERIFYING = 70
PROGRESS_SAVING = 90
PROGRESS_COMPLETE = 100


@celery_app.task(
    base=DatabaseTask, bind=True, name="app.tasks.pre_extract_content_task"
)
def pre_extract_content_task(self, processing_token, file_path, content_type):
    """Extract OCR/audio and run moderation before caption submission."""

    def update_progress(progress, status):
        self.update_state(
            state="PROGRESS", meta={"status": status, "progress": progress}
        )

    # Normalize and validate file path
    import os
    file_path = os.path.normpath(file_path)

    logger_print(f"[PRE-EXTRACT] Starting extraction for token: {processing_token}")
    logger_print(f"[PRE-EXTRACT] File: {file_path}")
    logger_print(f"[PRE-EXTRACT] Content type: {content_type}")

    # Check file exists before processing
    if not os.path.exists(file_path):
        logger_print(f"[PRE-EXTRACT] ERROR: File not found: {file_path}")
        return {
            "success": False,
            "error": f"File not found: {file_path}",
            "moderation_error": {
                "error": "File not found",
                "violations": ["file_not_found"],
                "message": "The uploaded file could not be found. Please try again.",
                "reason": "File may have been deleted or not saved correctly",
            },
        }

    token_user_id = None
    token_parts = processing_token.split("_", 1)
    if len(token_parts) == 2 and token_parts[0].isdigit():
        token_user_id = int(token_parts[0])

    try:
        # Initialize progress
        update_progress(PROGRESS_INITIALIZING, "Initializing extraction...")

        gemini_api_key = current_app.config.get("GEMINI_API_KEY")
        if not gemini_api_key:
            logger_print("[PRE-EXTRACT] ERROR: GEMINI_API_KEY not configured")
            return {"success": False, "error": "GEMINI_API_KEY not configured"}

        gemini_service = GeminiService(gemini_api_key)
        moderation_service = ContentModerationService()

        update_progress(
            PROGRESS_STARTING_ANALYSIS, f"Starting {content_type} analysis..."
        )
        logger_print("[PRE-EXTRACT] Starting PARALLEL extraction + moderation...")

        parallel_start = time.time()

        def extract_content():
            logger_print(
                f"[PRE-EXTRACT Thread-1] 🔍 Extracting content from {content_type}..."
            )
            try:
                if content_type == "image":
                    result = gemini_service.extract_text_from_image(file_path)
                    if not result.get("success", False):
                        logger_print(
                            f"[PRE-EXTRACT] ⚠️ OCR failed: {result.get('error', 'Unknown error')}, continuing without text"
                        )
                    return result.get("extracted_text", "")
                result = gemini_service.extract_speech_from_video_file(file_path)
                if not result.get("success", False):
                    logger_print(
                        f"[PRE-EXTRACT] ⚠️ Speech extraction failed: {result.get('error', 'Unknown error')}, continuing without transcript"
                    )
                return result.get("transcript", "")
            except Exception as exc:  # pragma: no cover - defensive
                logger_print(
                    f"[PRE-EXTRACT] ❌ Content extraction exception: {exc}, continuing without extracted content"
                )
                return ""

        def moderate_content():
            logger_print(f"[PRE-EXTRACT Thread-2] 🛡️  Moderating {content_type}...")
            if content_type == "image":
                return moderation_service.moderate_image(file_path)
            return moderation_service.moderate_video(file_path)

        extracted_content = None
        moderation_result = None

        with ThreadPoolExecutor(max_workers=2) as executor:
            future_extract = executor.submit(extract_content)
            future_moderate = executor.submit(moderate_content)
            future_map = {
                future_extract: (
                    "extract",
                    PROGRESS_EXTRACTION_COMPLETE,
                    "Content extracted, analyzing...",
                ),
                future_moderate: (
                    "moderate",
                    PROGRESS_MODERATION_COMPLETE,
                    "Safety check complete...",
                ),
            }

            for future in as_completed([future_extract, future_moderate]):
                task_type, progress, status = future_map[future]
                try:
                    if task_type == "extract":
                        extracted_content = future.result()
                    else:
                        moderation_result = future.result()
                    update_progress(progress, status)
                except Exception as exc:  # pragma: no cover - defensive
                    logger_print(f"[PRE-EXTRACT] ❌ {task_type} task failed: {exc}")
                    if task_type == "extract":
                        extracted_content = ""
                    else:
                        moderation_result = {"is_safe": False, "error": str(exc)}

        parallel_time = time.time() - parallel_start
        logger_print(
            f"[PRE-EXTRACT] ✅ PARALLEL processing complete in {parallel_time:.2f}s"
        )
        logger_print(
            f"[PRE-EXTRACT] Extracted content length: {len(extracted_content) if extracted_content else 0} chars"
        )

        update_progress(
            PROGRESS_VERIFYING, "Content analysis complete, verifying safety..."
        )

        if not moderation_result or not moderation_result.get("is_safe", False):
            from app.services.content_moderation_service import normalize_violations

            raw_violations = (
                moderation_result.get("violations", []) if moderation_result else []
            )
            normalized_violations = (
                normalize_violations(raw_violations) if raw_violations else []
            )

            logger_print("[PRE-EXTRACT] ⚠️  CONTENT MODERATION FAILED!")
            logger_print(f"[PRE-EXTRACT] Raw violations: {raw_violations}")

            return {
                "success": False,
                "error": "Content moderation failed",
                "moderation_error": {
                    "error": "Content violation",
                    "violations": normalized_violations,
                    "message": "Content contains inappropriate material and cannot be uploaded",
                    "reason": moderation_result.get("reason", "")
                    if moderation_result
                    else "Moderation check failed",
                },
            }

        logger_print("[PRE-EXTRACT] ✅ Content moderation passed")

        update_progress(PROGRESS_SAVING, "Saving results...")

        try:
            file_hash = compute_file_sha256(file_path)
        except Exception as hash_error:  # pragma: no cover - disk errors
            logger_print(f"[PRE-EXTRACT] ❌ Failed to fingerprint file: {hash_error}")
            return {"success": False, "error": "Unable to fingerprint uploaded file"}

        cache_data = {
            "extracted_content": extracted_content or "",
            "file_path": file_path,
            "content_type": content_type,
            "extraction_time": datetime.now(timezone.utc).isoformat(),
            "moderation_passed": True,
            "user_id": token_user_id,
            "file_hash": file_hash,
        }

        redis_client = get_redis_client()
        redis_key = processing_token_cache_key(processing_token)
        redis_client.setex(redis_key, 600, json.dumps(cache_data))

        logger_print(f"[PRE-EXTRACT] SUCCESS: Extraction cached in Redis: {redis_key}")
        logger_print("[PRE-EXTRACT] Cache TTL: 10 minutes")
        logger_print(
            "[PRE-EXTRACT] NO fact-checking performed (waiting for caption on submit)"
        )

        update_progress(PROGRESS_COMPLETE, "Extraction complete")

        return {
            "success": True,
            "processing_token": processing_token,
            "extracted_length": len(extracted_content) if extracted_content else 0,
        }

    except Exception as exc:  # pragma: no cover - defensive
        logger_print(f"[PRE-EXTRACT] ERROR: {exc}")
        import traceback

        traceback.print_exc()
        try:
            update_progress(0, f"Error: {exc}")
        except Exception:
            logger_print("[PRE-EXTRACT] Failed to update progress after error")
        return {"success": False, "error": str(exc)}
