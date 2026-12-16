"""Celery task for cleaning Redis caches."""

from __future__ import annotations

import json
import os
import traceback
from datetime import datetime, timezone

from celery_app import celery_app
from flask import current_app

from app.extensions import get_redis_client
from app.utils.cache_keys import processing_token_scan_pattern
from app.utils.redis_manager import get_redis_client_for_celery

from .base import DatabaseTask, logger_print


@celery_app.task(
    base=DatabaseTask, ignore_result=True, name="app.tasks.cleanup_redis_cache"
)
def cleanup_redis_cache():
    """Remove stale pre-extract caches, processing status keys, and Celery metadata."""

    logger_print("")
    logger_print("=" * 80)
    logger_print("🧹 CELERY TASK: Cleanup Redis Cache")
    logger_print("=" * 80)

    try:
        redis_client = get_redis_client()

        # Use centralized Redis manager for Celery client (connection pooling)
        celery_redis_client = get_redis_client_for_celery("celery")

        deleted_keys = 0
        errors: list[str] = []

        logger_print("[REDIS CLEANUP] Scanning for stale keys...")

        try:
            pre_extract_keys = list(
                redis_client.scan_iter(match=processing_token_scan_pattern(), count=100)
            )

            logger_print(
                f"[REDIS CLEANUP] Found {len(pre_extract_keys)} pre-extraction cache keys"
            )

            for key in pre_extract_keys:
                try:
                    ttl = redis_client.ttl(key)
                    if ttl == -1 or ttl > 600:
                        cached_data = redis_client.get(key)
                        if cached_data:
                            try:
                                data = json.loads(cached_data)
                                extraction_time_str = data.get("extraction_time")
                                if extraction_time_str:
                                    extraction_time = datetime.fromisoformat(
                                        extraction_time_str
                                    )
                                    age_seconds = (
                                        datetime.now(timezone.utc) - extraction_time
                                    ).total_seconds()
                                    if age_seconds > 600:
                                        redis_client.delete(key)
                                        deleted_keys += 1
                                        logger_print(
                                            f"[REDIS CLEANUP] Deleted stale processing token key: {key} (age: {age_seconds / 60:.1f} min)"
                                        )
                                else:
                                    redis_client.delete(key)
                                    deleted_keys += 1
                                    logger_print(
                                        f"[REDIS CLEANUP] Deleted malformed processing token key: {key}"
                                    )
                            except json.JSONDecodeError:
                                redis_client.delete(key)
                                deleted_keys += 1
                                logger_print(
                                    f"[REDIS CLEANUP] Deleted corrupted processing token key: {key}"
                                )
                except Exception as exc:  # pragma: no cover
                    error_msg = f"Failed to process key {key}: {exc}"
                    logger_print(f"[REDIS CLEANUP ERROR] {error_msg}")
                    errors.append(error_msg)

        except Exception as exc:
            error_msg = f"Failed to scan pre_extract keys: {exc}"
            logger_print(f"[REDIS CLEANUP ERROR] {error_msg}")
            errors.append(error_msg)

        try:
            status_keys = list(
                redis_client.scan_iter(match="processing_status:*", count=100)
            )

            if status_keys:
                logger_print(
                    f"[REDIS CLEANUP] Found {len(status_keys)} processing status keys"
                )

                for key in status_keys:
                    try:
                        ttl = redis_client.ttl(key)
                        if ttl == -1 or ttl > 600:
                            redis_client.delete(key)
                            deleted_keys += 1
                            logger_print(
                                f"[REDIS CLEANUP] Deleted long-lived status key: {key}"
                            )
                    except Exception as exc:  # pragma: no cover
                        error_msg = f"Failed to process status key {key}: {exc}"
                        logger_print(f"[REDIS CLEANUP ERROR] {error_msg}")
                        errors.append(error_msg)
        except Exception as exc:
            error_msg = f"Failed to scan processing_status keys: {exc}"
            logger_print(f"[REDIS CLEANUP ERROR] {error_msg}")
            errors.append(error_msg)

        celery_keys_deleted = 0
        try:
            logger_print(
                "[REDIS CLEANUP] Scanning for stale Celery task metadata keys (DB 0)..."
            )

            try:
                result_expires = current_app.config.get("CELERY_RESULT_EXPIRES", 3600)
            except RuntimeError:
                result_expires = int(os.getenv("CELERY_RESULT_EXPIRES", 3600))

            max_age_seconds = result_expires + 3600

            celery_meta_keys = list(
                celery_redis_client.scan_iter(match="celery-task-meta-*", count=100)
            )

            if celery_meta_keys:
                logger_print(
                    f"[REDIS CLEANUP] Found {len(celery_meta_keys)} Celery task metadata keys"
                )

                for key in celery_meta_keys:
                    try:
                        ttl = celery_redis_client.ttl(key)
                        if ttl == -1:
                            celery_redis_client.delete(key)
                            celery_keys_deleted += 1
                            logger_print(
                                f"[REDIS CLEANUP] Deleted Celery key without expiration: {key}"
                            )
                        elif ttl == -2:
                            continue
                        elif ttl > max_age_seconds:
                            try:
                                key_data = celery_redis_client.get(key)
                                if key_data:
                                    json.loads(key_data)
                                    celery_redis_client.delete(key)
                                    celery_keys_deleted += 1
                                    logger_print(
                                        f"[REDIS CLEANUP] Deleted potentially stale Celery key: {key} (TTL: {ttl}s)"
                                    )
                            except Exception as parse_error:  # pragma: no cover
                                logger_print(
                                    f"[REDIS CLEANUP] Failed to inspect Celery key {key}: {parse_error}"
                                )
                    except Exception as exc:  # pragma: no cover
                        error_msg = f"Failed to process Celery key {key}: {exc}"
                        logger_print(f"[REDIS CLEANUP ERROR] {error_msg}")
                        errors.append(error_msg)

            if celery_keys_deleted > 0:
                logger_print(
                    f"[REDIS CLEANUP] Deleted {celery_keys_deleted} stale Celery task metadata keys"
                )
            else:
                logger_print(
                    "[REDIS CLEANUP] No stale Celery keys found (all have proper expiration)"
                )

        except Exception as exc:
            error_msg = f"Failed to scan Celery task metadata keys: {exc}"
            logger_print(f"[REDIS CLEANUP ERROR] {error_msg}")
            errors.append(error_msg)

        total_deleted = deleted_keys + celery_keys_deleted
        logger_print("")
        logger_print("=" * 80)
        logger_print("✅ REDIS CLEANUP COMPLETE")
        logger_print(f"   Cache keys deleted (DB 1): {deleted_keys}")
        logger_print(f"   Celery keys deleted (DB 0): {celery_keys_deleted}")
        logger_print(f"   Total keys deleted: {total_deleted}")
        if errors:
            logger_print(f"   Errors: {len(errors)}")
        logger_print("=" * 80)
        logger_print("")

        return {
            "success": True,
            "keys_deleted": total_deleted,
            "cache_keys_deleted": deleted_keys,
            "celery_keys_deleted": celery_keys_deleted,
            "errors": errors if errors else None,
        }

    except Exception as exc:  # pragma: no cover
        logger_print(f"❌ REDIS CLEANUP FAILED: {exc}")
        traceback.print_exc()
        return {"success": False, "error": str(exc)}
