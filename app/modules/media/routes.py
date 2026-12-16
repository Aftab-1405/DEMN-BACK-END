"""
Background pre-processing endpoints for uploads.
Starts content extraction immediately after file selection (before user submits).
"""

import json
import logging
import os
import time
import uuid

from app.extensions import get_rate_limit, limiter
from app.utils.file_validation import (
    is_valid_image_file,
    is_valid_video_file,
    validate_file_size,
)
from celery.result import AsyncResult
from celery_app import celery_app
from flask import Blueprint, Response, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required, verify_jwt_in_request
from werkzeug.utils import secure_filename

logger = logging.getLogger(__name__)
uploads_bp = Blueprint("uploads", __name__)

TERMINAL_PREPROCESS_STATES = {"SUCCESS", "FAILURE", "REVOKED"}
PREPROCESS_POLL_INTERVAL = 0.5  # seconds between state checks


def allowed_file(filename, allowed_extensions):
    """Check if file extension is in allowed set"""
    if "." not in filename:
        return False

    ext = filename.rsplit(".", 1)[1].lower()
    return ext in allowed_extensions


def _build_preprocess_status_data(task):
    """Convert a Celery task state into a lightweight status dict."""
    task_info = task.info if task.info and isinstance(task.info, dict) else {}

    if task.state == "PENDING":
        return {
            "state": task.state,
            "status": "Task is waiting to start...",
            "progress": 0,
        }

    if task.state == "STARTED":
        return {
            "state": "PROGRESS",
            "status": task_info.get("status", "Processing started..."),
            "progress": task_info.get("progress", 5),
        }

    if task.state == "PROGRESS":
        return {
            "state": task.state,
            "status": task_info.get("status", "Processing..."),
            "progress": task_info.get("progress", 0),
        }

    if task.state == "SUCCESS":
        return {
            "state": task.state,
            "status": "Extraction complete",
            "progress": 100,
            "result": task.result,
        }

    if task.state == "FAILURE":
        error_msg = str(task_info) if task_info else "Task failed"
        if isinstance(task_info, dict) and "error" in task_info:
            error_msg = task_info["error"]
        return {"state": task.state, "status": error_msg, "progress": 0}

    return {
        "state": "PROGRESS",
        "status": f"Processing... (state: {task.state})",
        "progress": 10,
    }


def _preprocess_status_stream(task_id):
    """Yield SSE messages for a pre-processing Celery task."""
    try:
        while True:
            task = AsyncResult(task_id, app=celery_app)
            data = _build_preprocess_status_data(task)
            yield f"data: {json.dumps(data)}\n\n".encode()

            if task.state in TERMINAL_PREPROCESS_STATES:
                break

            time.sleep(PREPROCESS_POLL_INTERVAL)

    except GeneratorExit:
        logger.info(f"[SSE] Client disconnected from task {task_id} stream")
    except Exception as exc:
        logger.error(f"[SSE] Error in stream for task {task_id}: {exc}", exc_info=True)
        error_data = {
            "state": "FAILURE",
            "status": f"Stream error: {exc}",
            "progress": 0,
        }
        yield f"data: {json.dumps(error_data)}\n\n".encode()


@uploads_bp.route("/pre-process", methods=["POST"])
@jwt_required()
@limiter.limit(
    get_rate_limit("RATELIMIT_PRE_PROCESS")
)  # Limit pre-processing to prevent resource abuse
def pre_process_content():
    """
    BACKGROUND PRE-PROCESSING: Start content extraction immediately after file upload.
    This runs BEFORE user clicks submit, while they're typing caption.

    Returns processing_token to link with final post/reel creation.
    """
    try:
        logger.info("[PRE-PROCESS] Pre-processing request received")
        user_id = int(get_jwt_identity())

        # Get file and content type
        if "file" not in request.files:
            return jsonify({"error": "No file provided"}), 400

        file = request.files["file"]
        content_type = request.form.get("content_type")  # 'image' or 'video'

        if not file or file.filename == "":
            return jsonify({"error": "No file selected"}), 400

        if content_type not in ["image", "video"]:
            return jsonify(
                {"error": "Invalid content_type. Must be image or video"}
            ), 400

        # Use config as single source of truth for extensions
        allowed_exts = (
            current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
            if content_type == "image"
            else current_app.config["ALLOWED_VIDEO_EXTENSIONS"]
        )

        if not allowed_file(file.filename, allowed_exts):
            return jsonify({"error": f"Invalid file type for {content_type}"}), 400

        # Use config as single source of truth for max sizes
        limit_mb = (
            current_app.config["MAX_IMAGE_UPLOAD_MB"]
            if content_type == "image"
            else current_app.config["MAX_VIDEO_UPLOAD_MB"]
        )

        is_valid_size, size_mb = validate_file_size(file, limit_mb)
        if not is_valid_size:
            logger.warning(
                f"[PRE-PROCESS] Rejected {content_type} upload over limit "
                f"({size_mb:.2f}MB > {limit_mb}MB)"
            )
            return jsonify(
                {
                    "error": f"{content_type.capitalize()} exceeds maximum size of {limit_mb}MB"
                }
            ), 413

        # Validate file content matches declared type (magic bytes)
        if content_type == "image" and not is_valid_image_file(file):
            return jsonify(
                {
                    "error": "Invalid image file. File content does not match image format"
                }
            ), 400
        if content_type == "video" and not is_valid_video_file(file):
            return jsonify(
                {
                    "error": "Invalid video file. File content does not match video format"
                }
            ), 400

        # Generate unique processing token tied to the user
        processing_token = f"{user_id}_{uuid.uuid4().hex}"

        # Secure filename
        filename = secure_filename(file.filename)

        # Safely extract extension
        parts = filename.rsplit(".", 1)
        if len(parts) < 2:
            return jsonify({"error": "File must have a valid extension"}), 400
        ext = parts[1].lower()
        temp_filename = f"{processing_token}.{ext}"

        # Save to temp folder
        temp_folder = os.path.join(current_app.config["UPLOAD_FOLDER"], "temp")
        temp_path = os.path.join(temp_folder, temp_filename)

        file.save(temp_path)

        # Ensure file is flushed to disk (Windows race condition fix)
        try:
            with open(temp_path, "rb") as f:
                os.fsync(f.fileno())
        except OSError as sync_err:
            logger.warning(f"[PRE-PROCESS] File sync warning: {sync_err}")

        # Normalize path for cross-platform compatibility
        temp_path = os.path.normpath(temp_path)

        # Verify file exists before dispatching task
        if not os.path.exists(temp_path):
            logger.error(f"[PRE-PROCESS] File not found after save: {temp_path}")
            return jsonify({"error": "File save failed. Please try again."}), 500

        logger.info(f"[PRE-PROCESS] File saved to temp: {temp_path}")
        logger.debug(f"[PRE-PROCESS] Processing token: {processing_token}")
        logger.debug(f"[PRE-PROCESS] Content type: {content_type}")

        # Start background extraction task immediately
        from app.tasks import pre_extract_content_task

        # Use custom task_id with pre_extract prefix for easy identification in Redis DB 0
        custom_task_id = f"pre_extract_{processing_token}"
        task = pre_extract_content_task.apply_async(
            args=[processing_token, temp_path, content_type], task_id=custom_task_id
        )

        logger.info(f"[PRE-PROCESS] Background task started: {task.id}")

        return jsonify(
            {
                "success": True,
                "processing_token": processing_token,
                "task_id": task.id,
                "message": "Background processing started",
            }
        ), 200

    except Exception as e:
        logger.error(f"[PRE-PROCESS ERROR] {str(e)}", exc_info=True)
        return jsonify({"error": f"Pre-processing failed: {str(e)}"}), 500


@uploads_bp.route("/pre-process/stream/<task_id>", methods=["GET"])
@jwt_required(optional=True)
@limiter.limit(get_rate_limit("RATELIMIT_STATUS_CHECK"))
def stream_pre_process_status(task_id):
    """Real-time SSE stream of pre-processing task status"""
    try:
        verify_jwt_in_request(locations=["headers", "query_string"])
    except Exception:
        return jsonify({"error": "Unauthorized"}), 401

    response = Response(
        _preprocess_status_stream(task_id),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
            "Content-Type": "text/event-stream",
        },
        direct_passthrough=True,
    )
    response.headers["Content-Encoding"] = "identity"
    return response
