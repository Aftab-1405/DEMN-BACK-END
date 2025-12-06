"""Celery task for cleaning temporary upload files."""

from __future__ import annotations

import os
import time
from pathlib import Path

from celery_app import celery_app
from flask import current_app

from .base import DatabaseTask, logger_print


@celery_app.task(
    base=DatabaseTask, ignore_result=True, name="app.tasks.cleanup_temp_files"
)
def cleanup_temp_files():
    """Delete temp upload files older than 10 minutes."""

    logger_print("")
    logger_print("=" * 80)
    logger_print("🧹 CELERY TASK: Cleanup Temporary Files")
    logger_print("=" * 80)

    try:
        temp_dir = os.path.join(current_app.config.get("UPLOAD_FOLDER"), "temp")

        if not os.path.exists(temp_dir):
            logger_print(f"[CLEANUP] Temp directory doesn't exist yet: {temp_dir}")
            logger_print("[CLEANUP] Creating directory...")
            os.makedirs(temp_dir, exist_ok=True)
            return {
                "success": True,
                "message": "Temp directory created",
                "files_deleted": 0,
            }

        now = time.time()
        cutoff_time = now - (10 * 60)

        deleted_count = 0
        deleted_size = 0
        errors = []

        logger_print(f"[CLEANUP] Scanning directory: {temp_dir}")
        logger_print("[CLEANUP] Deleting files older than 10 minutes...")

        for file_path in Path(temp_dir).rglob("*"):
            if file_path.is_file():
                try:
                    file_mtime = file_path.stat().st_mtime
                    if file_mtime < cutoff_time:
                        file_size = file_path.stat().st_size
                        file_age_minutes = (now - file_mtime) / 60

                        logger_print(
                            f"[CLEANUP] Deleting: {file_path.name} (age: {file_age_minutes:.1f} min, size: {file_size / 1024:.2f} KB)"
                        )

                        os.remove(file_path)
                        deleted_count += 1
                        deleted_size += file_size

                except Exception as exc:  # pragma: no cover
                    error_msg = f"Failed to delete {file_path.name}: {exc}"
                    logger_print(f"[CLEANUP ERROR] {error_msg}")
                    errors.append(error_msg)

        logger_print("")
        logger_print("=" * 80)
        logger_print("✅ CLEANUP COMPLETE")
        logger_print(f"   Files deleted: {deleted_count}")
        logger_print(f"   Space freed: {deleted_size / 1024 / 1024:.2f} MB")
        if errors:
            logger_print(f"   Errors: {len(errors)}")
        logger_print("=" * 80)
        logger_print("")

        return {
            "success": True,
            "files_deleted": deleted_count,
            "bytes_freed": deleted_size,
            "errors": errors if errors else None,
        }

    except Exception as exc:  # pragma: no cover
        logger_print(f"❌ CLEANUP FAILED: {exc}")
        import traceback

        traceback.print_exc()
        return {"success": False, "error": str(exc)}
