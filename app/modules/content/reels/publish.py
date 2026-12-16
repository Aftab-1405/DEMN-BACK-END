import logging
import os
import uuid

from flask import current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update

from app.extensions import get_rate_limit, limiter, redis_client
from app.models import Reel, User, db
from app.services.cache_invalidation_service import invalidate_cache
from app.utils.file_validation import (
    compute_file_sha256,
    is_valid_video_file,
    validate_file_size,
    validate_url_path_length,
)
from app.utils.processing_token import (
    ProcessingTokenError,
    bind_processing_token,
    fetch_processing_payload,
    validate_processing_payload,
)

from ..policy import (
    MAX_CAPTION_LENGTH,
)
from .blueprint import reels_bp

logger = logging.getLogger(__name__)


def allowed_file(filename, allowed_extensions):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


@reels_bp.route("/", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_REEL_CREATION"))
def create_reel():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)

    logger.info(f"🎥 REEL UPLOAD STARTED - User: {user.username} (ID: {user_id})")

    filepath = None

    if "video" not in request.files:
        return jsonify({"error": "No video file provided"}), 400

    file = request.files["video"]
    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    # Use config as single source of truth
    max_video_mb = current_app.config["MAX_VIDEO_UPLOAD_MB"]
    allowed_exts = current_app.config["ALLOWED_VIDEO_EXTENSIONS"]

    if not allowed_file(file.filename, allowed_exts):
        return jsonify({"error": "Invalid file type"}), 400

    is_valid_size, size_mb = validate_file_size(file, max_video_mb)
    if not is_valid_size:
        return jsonify(
            {"error": f"Video exceeds maximum size of {max_video_mb}MB"}
        ), 413

    if not is_valid_video_file(file):
        return jsonify(
            {"error": "Invalid video file. File content does not match video format"}
        ), 400

    try:
        file_ext = file.filename.rsplit(".", 1)[1].lower()
        filename = f"{uuid.uuid4().hex}.{file_ext}"
        filepath = os.path.join(current_app.config["UPLOAD_FOLDER"], "videos", filename)

        file.save(filepath)

        def cleanup_uploaded_file():
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except OSError as cleanup_err:
                    logger.warning(f"Failed to cleanup file {filepath}: {cleanup_err}")

        try:
            file_hash = compute_file_sha256(filepath)
        except Exception as hash_error:
            cleanup_uploaded_file()
            logger.error(
                f"Failed to fingerprint uploaded video: {hash_error}", exc_info=True
            )
            return jsonify({"error": "Unable to verify uploaded file integrity"}), 500

        caption = request.form.get("caption", "").strip()

        # SECURITY: Validate caption length
        if len(caption) > MAX_CAPTION_LENGTH:
            cleanup_uploaded_file()
            return jsonify(
                {
                    "error": f"Caption too long. Maximum {MAX_CAPTION_LENGTH} characters allowed",
                    "max_length": MAX_CAPTION_LENGTH,
                }
            ), 400

        processing_token = request.form.get("processing_token")
        if not processing_token:
            cleanup_uploaded_file()
            return jsonify({"error": "Processing token is required"}), 400

        try:
            token_payload = fetch_processing_payload(redis_client, processing_token)
        except ProcessingTokenError as token_error:
            cleanup_uploaded_file()
            logger.error(f"Processing token payload corrupted: {token_error}")
            return jsonify(
                {
                    "error": "Processing token invalid",
                    "message": "Please re-run pre-processing before uploading.",
                }
            ), 400

        if not token_payload:
            cleanup_uploaded_file()
            return jsonify(
                {
                    "error": "Processing token invalid or expired",
                    "message": "Please re-run pre-processing before uploading.",
                }
            ), 400

        validation_error = validate_processing_payload(
            token_payload,
            user_id=user_id,
            file_hash=file_hash,
            expected_content_type="video",
        )
        if validation_error:
            cleanup_uploaded_file()
            return jsonify(
                {
                    "error": "Processing token validation failed",
                    "message": validation_error,
                }
            ), 400

        # Generate the URL path that will be stored in database
        video_url = f"/static/uploads/videos/{filename}"

        # SECURITY: Validate URL path length against database String(255) constraint
        is_valid_url_length, url_length = validate_url_path_length(video_url)
        if not is_valid_url_length:
            cleanup_uploaded_file()
            logger.warning(f"Generated video URL path too long: {url_length} chars")
            return jsonify(
                {
                    "error": f"Generated file path too long ({url_length} chars). Maximum 255 characters allowed."
                }
            ), 400

        reel = Reel(
            user_id=user_id,
            video_url=video_url,
            caption=caption,
            verification_status="pending",
            processing_status="pending_moderation",
        )

        db.session.add(reel)
        # Use database-level increment to avoid race conditions
        db.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(posts_count=func.coalesce(User.posts_count, 0) + 1)
        )
        db.session.commit()

        # Centralized cache invalidation - automatically handles analytics and user profile
        invalidate_cache(model="Reel", operation="create", instance=reel)

        bound_processing_token = None
        try:
            bound_processing_token = bind_processing_token(
                redis_client,
                processing_token,
                content_type="reel",
                content_id=reel.id,
                payload=token_payload,
            )
        except ProcessingTokenError as bind_error:
            logger.warning(
                f"Failed to bind processing token for reel #{reel.id}: {bind_error}"
            )

        try:
            from app.tasks import fact_check_reel_task

            task = fact_check_reel_task.apply_async(
                args=[reel.id], kwargs={"processing_token": bound_processing_token}
            )
            logger.info(f"Celery task dispatched: {task.id}")
        except Exception as e:
            logger.error(f"Failed to dispatch Celery task: {str(e)}")

        return jsonify(
            {
                "message": "Reel created successfully",
                "reel": reel.to_dict(current_user_id=user_id),
                "needs_fact_check": True,
            }
        ), 201

    except Exception as e:
        db.session.rollback()
        if filepath and os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError as cleanup_err:
                logger.warning(f"Failed to cleanup file {filepath}: {cleanup_err}")
        logger.error(f"❌ REEL UPLOAD ERROR: {str(e)}", exc_info=True)
        return jsonify({"error": "Failed to create reel"}), 500
