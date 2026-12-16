import logging
import os
import uuid

from flask import current_app, g, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update

from app.extensions import get_rate_limit, limiter, redis_client
from app.middleware.logging_config import WorkflowLogger
from app.models import Post, User, db
from app.services.cache_invalidation_service import invalidate_cache
from app.utils.cache_keys import (
    processing_token_cache_key,
)
from app.utils.file_validation import (
    compute_file_sha256,
    is_valid_image_file,
    validate_file_size,
    validate_url_path_length,
)
from app.utils.processing_token import (
    ProcessingTokenError,
    bind_processing_token,
    fetch_processing_payload,
    validate_processing_payload,
)

from ..policy import MAX_CAPTION_LENGTH
from .blueprint import posts_bp

logger = logging.getLogger(__name__)
wf_logger = WorkflowLogger(__name__)


def allowed_file(filename, allowed_extensions):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


@posts_bp.route("/", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_POST_CREATION"))
def create_post():
    """Create a new post"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    g.current_user = user

    wf_logger.log_api_start("POST", "/api/posts/")
    wf_logger.log_user_action(
        "CREATE_POST", f"User {user.username} starting post upload"
    )

    wf_logger.start_timer("validation")

    if "image" not in request.files:
        wf_logger.log_validation("image_present", False)
        return jsonify({"error": "No image file provided"}), 400

    file = request.files["image"]

    if file.filename == "":
        wf_logger.log_validation("filename_not_empty", False)
        return jsonify({"error": "No file selected"}), 400

    # Use config as single source of truth
    max_image_mb = current_app.config["MAX_IMAGE_UPLOAD_MB"]
    allowed_exts = current_app.config["ALLOWED_IMAGE_EXTENSIONS"]

    if not allowed_file(file.filename, allowed_exts):
        wf_logger.log_validation("file_extension", False)
        return jsonify({"error": "Invalid file type"}), 400

    is_valid_size, size_mb = validate_file_size(file, max_image_mb)
    if not is_valid_size:
        wf_logger.log_validation("image_size", False)
        return jsonify(
            {"error": f"Image exceeds maximum size of {max_image_mb}MB"}
        ), 413

    if not is_valid_image_file(file):
        wf_logger.log_validation("image_magic_bytes", False)
        return jsonify(
            {"error": "Invalid image file. File content does not match image format"}
        ), 400

    validation_time = wf_logger.end_timer("validation")
    wf_logger.log_validation("image_upload", True, duration_ms=validation_time)

    filepath = None

    try:
        file_ext = file.filename.rsplit(".", 1)[1].lower()
        filename = f"{uuid.uuid4().hex}.{file_ext}"
        filepath = os.path.join(current_app.config["UPLOAD_FOLDER"], "images", filename)

        wf_logger.start_timer("file_upload")
        wf_logger.log_file_operation("image", "UPLOAD_START", filename)

        file.save(filepath)
        file_size_mb = os.path.getsize(filepath) / (1024 * 1024)
        upload_time = wf_logger.end_timer("file_upload")
        wf_logger.log_file_operation(
            "image",
            "UPLOAD_COMPLETE",
            f"{filename} ({file_size_mb:.2f} MB)",
            duration_ms=upload_time,
        )

        def cleanup_uploaded_file():
            if filepath and os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except OSError as cleanup_err:
                    logger.warning(f"Failed to cleanup file {filepath}: {cleanup_err}")

        try:
            file_hash = compute_file_sha256(filepath)
        except Exception as hash_error:
            cleanup_uploaded_file()
            logger.error(
                f"Failed to fingerprint uploaded image: {hash_error}", exc_info=True
            )
            return jsonify({"error": "Unable to verify uploaded file integrity"}), 500

        caption = request.form.get("caption", "").strip()

        # SECURITY: Validate caption length
        if len(caption) > MAX_CAPTION_LENGTH:
            wf_logger.log_validation("caption_length", False)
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
            wf_logger.log_workflow(
                "error", "Missing processing_token - pre-processing required"
            )
            return jsonify(
                {
                    "error": "Processing token missing",
                    "message": "Please run pre-processing before uploading. processing_token is required.",
                }
            ), 400

        token_key = processing_token_cache_key(processing_token)
        wf_logger.log_redis_operation("GET", token_key)
        try:
            token_payload = fetch_processing_payload(redis_client, processing_token)
        except ProcessingTokenError as token_error:
            cleanup_uploaded_file()
            wf_logger.log_workflow(
                "error", f"Processing token payload corrupted: {token_error}"
            )
            return jsonify(
                {
                    "error": "Processing token invalid",
                    "message": "Please re-run pre-processing before uploading.",
                }
            ), 400

        if not token_payload:
            cleanup_uploaded_file()
            wf_logger.log_workflow(
                "error",
                f"Processing token invalid or expired: {token_key}",
            )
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
            expected_content_type="image",
        )
        if validation_error:
            cleanup_uploaded_file()
            wf_logger.log_workflow(
                "error", f"Processing token validation failed: {validation_error}"
            )
            return jsonify(
                {
                    "error": "Processing token validation failed",
                    "message": validation_error,
                }
            ), 400

        wf_logger.start_timer("db_create")

        # Generate the URL path that will be stored in database
        image_url = f"/static/uploads/images/{filename}"

        # SECURITY: Validate URL path length against database String(255) constraint
        is_valid_url_length, url_length = validate_url_path_length(image_url)
        if not is_valid_url_length:
            cleanup_uploaded_file()
            wf_logger.log_validation("url_path_length", False)
            return jsonify(
                {
                    "error": f"Generated file path too long ({url_length} chars). Maximum 255 characters allowed."
                }
            ), 400

        post = Post(
            user_id=user_id,
            image_url=image_url,
            caption=caption,
            verification_status="pending",
            processing_status="pending_moderation",
        )

        db.session.add(post)
        # Use database-level increment to avoid race conditions
        db.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(posts_count=func.coalesce(User.posts_count, 0) + 1)
        )
        db.session.commit()

        # Centralized cache invalidation - automatically handles analytics and user profile
        invalidate_cache(model="Post", operation="create", instance=post)
        bound_processing_token = None
        try:
            bound_processing_token = bind_processing_token(
                redis_client,
                processing_token,
                content_type="post",
                content_id=post.id,
                payload=token_payload,
            )
        except ProcessingTokenError as bind_error:
            wf_logger.log_workflow(
                "warning", f"Processing token binding failed: {bind_error}"
            )

        db_time = wf_logger.end_timer("db_create")

        wf_logger.log_db_operation(
            "INSERT",
            f"Post #{post.id} created (awaiting background moderation)",
            duration_ms=db_time,
        )

        try:
            from app.tasks import fact_check_post_task

            task = fact_check_post_task.apply_async(
                args=[post.id], kwargs={"processing_token": bound_processing_token}
            )
            wf_logger.log_celery_dispatch("fact_check_post_task", task.id, [post.id])
        except Exception as e:
            wf_logger.log_workflow(
                "error", f"CELERY DISPATCH FAILED: {str(e)}", level="error"
            )

        wf_logger.log_api_end("POST", "/api/posts/", 200)
        wf_logger.log_user_action(
            "CREATE_POST_SUCCESS", f"Post #{post.id} created by {user.username}"
        )

        return jsonify(
            {
                "message": "Post created successfully",
                "post": post.to_dict(current_user_id=user_id),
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
        logger.error(
            f"❌ POST UPLOAD ERROR - User {user.username}: {str(e)}", exc_info=True
        )
        return jsonify({"error": "Failed to create post"}), 500
