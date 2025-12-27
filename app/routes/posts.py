import json
import logging
import os
import uuid

from app import cache, get_rate_limit, limiter, redis_client
from app.middleware.logging_config import WorkflowLogger
from app.middleware.security import sanitize_request_data
from app.models import Comment, FactCheck, Like, Post, User, db
from app.services.cache_invalidation_service import invalidate_cache
from app.services.comment_suggestion_service import get_default_comment_suggestions
from app.services.content_moderation_service import get_moderation_service
from app.tasks import generate_comment_suggestions_task
from app.utils.cache_keys import (
    comment_suggestions_cache_key,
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
from flask import Blueprint, current_app, g, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required, verify_jwt_in_request
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

posts_bp = Blueprint("posts", __name__)
logger = logging.getLogger(__name__)
wf_logger = WorkflowLogger(__name__)

# Industry standard limits
MAX_CAPTION_LENGTH = 2200  # Instagram standard
MAX_COMMENT_LENGTH = 8000  # Facebook/Instagram max for discussion

DB_POLL_THRESHOLD = 10  # Reduced from 30 to 10 for faster fallback
HEARTBEAT_INTERVAL = 5  # Send heartbeat every 5 iterations (0.5 seconds)
MSG_POST_NOT_FOUND = "Post not found"
COMMENT_SUGGESTION_PROCESSING_TTL = 300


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


def make_posts_feed_cache_key():
    """Generate cache key prefix for /api/posts/ endpoint including user_id for personalized data"""
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(max(1, request.args.get("per_page", 20, type=int)), 100)
    user_id = get_jwt_identity() or "anonymous"
    return f"posts_feed:{user_id}:page={page}:per_page={per_page}"


@posts_bp.route("/", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_POSTS_FEED"))
@jwt_required()
@cache.cached(timeout=60, key_prefix=make_posts_feed_cache_key)
def get_posts():
    """Get posts feed (OPTIMIZED & CACHED) - Requires authentication"""
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(
        max(1, request.args.get("per_page", 20, type=int)), 100
    )  # Cap at 100

    current_user_id = int(get_jwt_identity())

    # 1. Fetch posts
    posts_pagination = (
        Post.query.options(joinedload(Post.author))
        .filter(Post.verification_status != "pending")
        .order_by(Post.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    posts_items = posts_pagination.items

    liked_post_ids = set()
    fact_checks_map = {}

    if posts_items:
        post_ids = [p.id for p in posts_items]

        # 2. Batch Fetch Likes (1 Query)
        likes = Like.query.filter(
            Like.user_id == current_user_id, Like.post_id.in_(post_ids)
        ).all()
        liked_post_ids = {like.post_id for like in likes}

        # 3. Batch Fetch Fact Checks (1 Query)
        # We fetch all fact checks for these posts
        fact_checks = (
            FactCheck.query.filter(FactCheck.post_id.in_(post_ids))
            .order_by(FactCheck.created_at.asc())
            .all()
        )  # Oldest first

        # Map post_id to its LATEST fact check
        # Since we iterate oldest to newest, the last one in the loop for a post_id will be the latest
        for fc in fact_checks:
            fact_checks_map[fc.post_id] = fc

    # 4. Serialize
    posts_data = []
    for post in posts_items:
        is_liked = post.id in liked_post_ids
        # Retrieve pre-fetched fact check (or None)
        fact_check_obj = fact_checks_map.get(post.id)

        posts_data.append(
            post.to_dict(
                current_user_id=current_user_id,
                is_liked=is_liked,
                fact_check=fact_check_obj,
            )
        )

    return jsonify(
        {
            "posts": posts_data,
            "total": posts_pagination.total,
            "pages": posts_pagination.pages,
            "current_page": page,
        }
    ), 200


def make_post_cache_key():
    """Generate cache key prefix for /api/posts/<post_id> endpoint including user_id for personalized data"""
    post_id = request.view_args.get("post_id")
    user_id = get_jwt_identity() or "anonymous"
    return f"post:{post_id}:user:{user_id}"


@posts_bp.route("/<int:post_id>", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_POST_LOOKUP"))
@jwt_required()
@cache.cached(timeout=120, key_prefix=make_post_cache_key)
def get_post(post_id):
    """Get a single post (CACHED) - Requires authentication"""
    # Flask-Caching automatically includes function arguments (post_id) in cache key
    post = Post.query.options(joinedload(Post.author)).get(post_id)

    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    current_user_id = int(get_jwt_identity())

    # Batch fetch fact-check and like status for better performance
    fact_check = None
    is_liked = False

    # Fetch latest fact-check
    fact_check = post.fact_checks.order_by(FactCheck.created_at.desc()).first()

    # Check if current user liked this post
    is_liked = (
        Like.query.filter_by(user_id=current_user_id, post_id=post_id).first()
        is not None
    )

    return jsonify(
        {
            "post": post.to_dict(
                current_user_id=current_user_id,
                is_liked=is_liked,
                fact_check=fact_check,
            )
        }
    ), 200


@posts_bp.route("/<int:post_id>/processing-status/stream", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_STATUS_CHECK"))
def post_processing_stream(post_id):
    from flask import Response, stream_with_context

    token = request.args.get("token")
    if not token:
        return jsonify({"error": "Missing authentication token"}), 401

    try:
        verify_jwt_in_request(optional=False, locations=["query_string"])
        user_id = int(get_jwt_identity())

        post = Post.query.get(post_id)
        if not post:
            return jsonify({"error": MSG_POST_NOT_FOUND}), 404
        if post.user_id != user_id:
            return jsonify({"error": "Unauthorized"}), 403

        logger.info(
            f"[SSE] User {user_id} connected to post {post_id} processing stream"
        )
    except Exception as e:
        logger.error(f"[SSE] Authentication failed: {e}")
        return jsonify({"error": "Invalid authentication token"}), 401

    def generate():
        from app.services.processing_status_service import get_processing_status_service

        progress_map = {
            "pending": {
                "progress": 5,
                "message": "Post queued for processing...",
                "step": "1/3",
            },
            "pending_moderation": {
                "progress": 10,
                "message": "Awaiting content moderation...",
                "step": "1/3",
            },
            "moderating": {
                "progress": 20,
                "message": "Checking content safety...",
                "step": "1/3",
            },
            "extracting_content": {
                "progress": 35,
                "message": "Extracting content from image...",
                "step": "2/3",
            },
            "classifying_nature": {
                "progress": 55,
                "message": "Classifying content type...",
                "step": "2/3",
            },
            "verifying_facts": {
                "progress": 75,
                "message": "AI is analyzing claims and verifying facts...",
                "step": "2/3",
            },
            "complete": {
                "progress": 100,
                "message": "Processing complete!",
                "step": "3/3",
            },
            "error": {"progress": 0, "message": "Processing failed", "step": ""},
            "rejected": {
                "progress": 0,
                "message": "Content rejected during moderation",
                "step": "",
            },
        }

        progress_info = progress_map.get(
            post.processing_status,
            {"progress": 50, "message": "Processing...", "step": ""},
        )

        initial_data = {
            "type": "connected",
            "post_id": post_id,
            "processing_status": post.processing_status,
            "verification_status": post.verification_status,
            "progress": progress_info["progress"],
            "message": progress_info["message"],
            "step": progress_info["step"],
        }
        yield f"data: {json.dumps(initial_data)}\n\n".encode()

        processing_service = get_processing_status_service()
        pubsub = processing_service.subscribe_to_content("post", post_id)

        if not pubsub:
            return

        last_status = post.processing_status
        last_verification = post.verification_status
        no_message_count = 0
        heartbeat_count = 0

        try:
            while True:
                # [FIX] Reduced timeout from 1.0 to 0.1 seconds for near-instant updates
                message = pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=0.1
                )

                if message and message["type"] == "message":
                    no_message_count = 0
                    heartbeat_count = 0
                    try:
                        status_data = json.loads(message["data"])
                        last_status = status_data.get("processing_status", last_status)
                        last_verification = status_data.get(
                            "verification_status", last_verification
                        )

                        sse_data = f"data: {json.dumps(status_data)}\n\n".encode()
                        yield sse_data

                        if status_data.get("processing_status") in [
                            "complete",
                            "error",
                            "rejected",
                        ]:
                            break
                    except Exception as parse_err:
                        logger.debug(f"[SSE] Error parsing Redis message: {parse_err}")
                else:
                    no_message_count += 1
                    heartbeat_count += 1

                    # [FIX] Only send heartbeat periodically, not every iteration
                    if heartbeat_count >= HEARTBEAT_INTERVAL:
                        heartbeat_count = 0
                        yield b":heartbeat\n\n"

                    # [FIX] Faster DB polling fallback - needs app context
                    if no_message_count >= DB_POLL_THRESHOLD:
                        no_message_count = 0
                        db.session.expire(post)
                        current_post = Post.query.get(post_id)

                        if current_post:
                            current_status = current_post.processing_status
                            current_verification = current_post.verification_status

                            if (
                                current_status != last_status
                                or current_verification != last_verification
                            ):
                                progress_info = progress_map.get(
                                    current_status,
                                    {
                                        "progress": 50,
                                        "message": "Processing...",
                                        "step": "",
                                    },
                                )
                                status_data = {
                                    "post_id": post_id,
                                    "processing_status": current_status,
                                    "verification_status": current_verification,
                                    "progress": progress_info["progress"],
                                    "message": progress_info["message"],
                                    "step": progress_info["step"],
                                }
                                last_status = current_status
                                last_verification = current_verification
                                yield f"data: {json.dumps(status_data)}\n\n".encode()

                            if current_status in ["complete", "error", "rejected"]:
                                break
                        else:
                            break

        except GeneratorExit:
            logger.info(f"[SSE] User {user_id} disconnected")
        except Exception as e:
            logger.error(f"[SSE] Error: {e}")
        finally:
            try:
                pubsub.unsubscribe()
                pubsub.close()
            except Exception as e:
                logger.warning(f"Redis cleanup failed: {e}")

    # Create SSE response with proper headers to prevent buffering
    # Use stream_with_context for Flask app context (needed for db operations)
    # but still use direct_passthrough to prevent buffering
    response = Response(
        stream_with_context(generate()),  # Needed for app context in generator
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
            "Content-Type": "text/event-stream",
        },
        direct_passthrough=True,  # Critical: prevents Flask from buffering the response
    )

    # Disable compression for SSE streams (prevents buffering)
    response.headers["Content-Encoding"] = "identity"

    return response


@posts_bp.route("/<int:post_id>", methods=["DELETE"])
@limiter.limit(get_rate_limit("RATELIMIT_POST_DELETION"))
@jwt_required()
def delete_post(post_id):
    user_id = int(get_jwt_identity())
    post = Post.query.get(post_id)

    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    if post.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    try:
        # IMPORTANT: Capture username BEFORE deletion for cache invalidation
        # After db.session.delete() and commit(), post.author relationship becomes inaccessible
        # which causes cache invalidation to fail silently (returns empty patterns)
        author_username = post.author.username if post.author else None

        if post.image_url:
            filepath = os.path.join(current_app.root_path, post.image_url.lstrip("/"))
            if os.path.exists(filepath):
                os.remove(filepath)

        # Use database-level decrement to avoid race conditions
        db.session.execute(
            update(User)
            .where(User.id == post.user_id)
            .values(
                posts_count=func.greatest(func.coalesce(User.posts_count, 0) - 1, 0)
            )
        )

        db.session.delete(post)
        db.session.commit()

        # Build additional patterns to ensure user posts cache is invalidated
        # This is necessary because post.author is inaccessible after deletion
        additional_patterns = []
        if author_username:
            additional_patterns.append(f"user_posts:{author_username}:*")
            additional_patterns.append(f"user_profile:{author_username}:*")
            additional_patterns.append(f"ai_search:{author_username}:*")

        # Centralized cache invalidation - automatically handles analytics and user profile
        invalidate_cache(
            model="Post",
            operation="delete",
            instance=post,
            additional_patterns=additional_patterns,
        )

        return jsonify({"message": "Post deleted successfully"}), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete post {post_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to delete post"}), 500


@posts_bp.route("/<int:post_id>/comments", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_CREATION"))
@jwt_required()
def add_comment(post_id):
    user_id = int(get_jwt_identity())
    post = Post.query.get(post_id)

    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    data = sanitize_request_data(request.get_json() or {})
    text = data.get("text", "").strip()

    if not text:
        return jsonify({"error": "Comment text is required"}), 400

    # SECURITY: Validate comment length
    if len(text) > MAX_COMMENT_LENGTH:
        return jsonify(
            {
                "error": f"Comment too long. Maximum {MAX_COMMENT_LENGTH} characters allowed",
                "max_length": MAX_COMMENT_LENGTH,
            }
        ), 400

    # Content moderation check - REQUIRED for security
    try:
        moderation_service = get_moderation_service()
        if not moderation_service:
            logger.error(
                "Content moderation service unavailable - blocking comment for safety"
            )
            return jsonify(
                {
                    "error": "Content moderation service unavailable",
                    "moderation_error": {
                        "error": "Content moderation service unavailable",
                        "message": "Content moderation is temporarily unavailable. Comments are blocked for safety.",
                        "violations": [],
                        "reason": "Moderation service is not configured. Please contact support.",
                    },
                }
            ), 503

        text_moderation = moderation_service.moderate_text(text)

        if not text_moderation.get("is_safe", True):
            from app.services.content_moderation_service import normalize_violations

            violations = text_moderation.get("violations", [])
            normalized_violations = (
                normalize_violations(violations) if violations else []
            )

            return jsonify(
                {
                    "error": "Content policy violation detected",
                    "moderation_error": {
                        "error": "Content violation",
                        "message": "Your comment contains inappropriate content and cannot be posted.",
                        "violations": normalized_violations,
                        "reason": text_moderation.get(
                            "reason", "Your comment violates our community guidelines."
                        ),
                    },
                }
            ), 400
    except Exception as moderation_error:
        logger.error(f"Content moderation failed: {str(moderation_error)}")
        # Fail-safe: Block comment if moderation fails
        return jsonify(
            {
                "error": "Content moderation check failed",
                "moderation_error": {
                    "error": "Content moderation error",
                    "message": "Unable to verify comment safety. Comment blocked for security.",
                    "violations": [],
                    "reason": "Moderation system encountered an error. Please try again later.",
                },
            }
        ), 500

    try:
        comment = Comment(user_id=user_id, post_id=post_id, text=text)
        db.session.add(comment)
        # Use database-level increment to avoid race conditions
        db.session.execute(
            update(Post)
            .where(Post.id == post_id)
            .values(comments_count=func.coalesce(Post.comments_count, 0) + 1)
        )
        db.session.commit()

        # Centralized cache invalidation
        invalidate_cache(model="Comment", operation="create", instance=comment)

        from app.routes.notifications import create_notification

        create_notification(
            user_id=post.user_id,
            actor_id=user_id,
            notification_type="comment",
            post_id=post_id,
            comment_id=comment.id,
        )

        # Broadcast real-time content update to all viewers
        try:
            from app.services.content_update_service import get_content_update_service

            content_service = get_content_update_service()
            # Refresh post to get updated comment count
            db.session.refresh(post)
            content_service.publish_comment_update(
                content_type="post",
                content_id=post_id,
                comments_count=post.comments_count,
                comment_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast comment update: {broadcast_error}")

        return jsonify(
            {"message": "Comment added successfully", "comment": comment.to_dict()}
        ), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


def make_post_comments_cache_key():
    """Generate cache key prefix for /api/posts/<post_id>/comments endpoint"""
    post_id = request.view_args.get("post_id")
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(max(1, request.args.get("per_page", 20, type=int)), 100)
    user_id = get_jwt_identity() or "anonymous"
    return f"post_comments:{post_id}:user:{user_id}:page={page}:per_page={per_page}"


@posts_bp.route("/<int:post_id>/comments", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_LOOKUP"))
@jwt_required()
@cache.cached(timeout=60, key_prefix=make_post_comments_cache_key)
def get_comments(post_id):
    post = Post.query.get(post_id)
    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(
        max(1, request.args.get("per_page", 20, type=int)), 100
    )  # Cap at 100

    comments_pagination = (
        Comment.query.options(joinedload(Comment.author))
        .filter_by(post_id=post_id)
        .order_by(Comment.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    comments = [comment.to_dict() for comment in comments_pagination.items]

    return jsonify(
        {
            "comments": comments,
            "total": comments_pagination.total,
            "pages": comments_pagination.pages,
            "current_page": page,
        }
    ), 200


@posts_bp.route("/<int:post_id>/comment-suggestions", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_SUGGESTIONS"))
@jwt_required()
def get_comment_suggestions(post_id):
    """Get AI-generated comment suggestions for a post asynchronously."""

    post = Post.query.get(post_id)
    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    cache_key = comment_suggestions_cache_key(post_id, "post")
    cached = cache.get(cache_key)
    if cached and isinstance(cached, dict) and "suggestions" in cached:
        return jsonify({"status": "ready", "suggestions": cached["suggestions"]}), 200

    processing_key = f"{cache_key}:processing"
    task_key = f"{cache_key}:task"

    # redis_client returns strings (decode_responses=True)
    task_id = redis_client.get(task_key)

    processing_flag = redis_client.get(processing_key)
    if not processing_flag:
        redis_client.set(
            processing_key, "1", nx=True, ex=COMMENT_SUGGESTION_PROCESSING_TTL
        )
        async_result = generate_comment_suggestions_task.apply_async(
            args=[post_id, "post"], queue="fact_checking"
        )
        task_id = async_result.id
        redis_client.set(task_key, task_id, ex=COMMENT_SUGGESTION_PROCESSING_TTL)

    fallback = []
    if not (post.caption or "").strip():
        fallback = get_default_comment_suggestions("post")
    return (
        jsonify(
            {
                "status": "processing",
                "task_id": task_id,
                "poll_after_seconds": 3,
                "suggestions": fallback,
                "message": "Suggestions are being generated. Please retry shortly.",
            }
        ),
        202,
    )


@posts_bp.route("/<int:post_id>/like", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LIKE_ACTIONS"))
@jwt_required()
def like_post(post_id):
    """Like a post with race condition protection"""
    user_id = int(get_jwt_identity())
    post = Post.query.get(post_id)

    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    try:
        # SECURITY: Use database constraint to prevent race conditions
        # Try to insert the like - database unique constraint will prevent duplicates
        like = Like(user_id=user_id, post_id=post_id)
        db.session.add(like)

        # Use database-level increment to avoid race conditions
        db.session.execute(
            update(Post)
            .where(Post.id == post_id)
            .values(likes_count=func.coalesce(Post.likes_count, 0) + 1)
        )
        db.session.commit()

        # Centralized cache invalidation
        invalidate_cache(model="Like", operation="create", instance=like)

        # Create notification after successful commit
        try:
            from app.routes.notifications import create_notification

            create_notification(
                user_id=post.user_id,
                actor_id=user_id,
                notification_type="like",
                post_id=post_id,
            )
        except Exception as notif_error:
            logger.error(f"Failed to create like notification: {notif_error}")

        # Refresh to get updated count
        db.session.refresh(post)

        # Broadcast real-time content update to all viewers
        try:
            from app.services.content_update_service import get_content_update_service

            content_service = get_content_update_service()
            content_service.publish_like_update(
                content_type="post",
                content_id=post_id,
                likes_count=post.likes_count,
                is_liked_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast like update: {broadcast_error}")

        return jsonify(
            {"message": "Post liked successfully", "likes_count": post.likes_count}
        ), 201

    except IntegrityError:
        # RACE CONDITION: Like already exists (duplicate insert attempt)
        db.session.rollback()
        # Fetch the post again to get current like count
        db.session.refresh(post)
        return jsonify(
            {"message": "Post already liked", "likes_count": post.likes_count}
        ), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to like post {post_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to like post"}), 500


@posts_bp.route("/<int:post_id>/unlike", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LIKE_ACTIONS"))
@jwt_required()
def unlike_post(post_id):
    """Unlike a post with race condition protection"""
    user_id = int(get_jwt_identity())
    post = Post.query.get(post_id)

    if not post:
        return jsonify({"error": MSG_POST_NOT_FOUND}), 404

    try:
        # SECURITY: Use atomic delete with filter to prevent race conditions
        # Delete returns number of rows affected
        like = Like.query.filter_by(user_id=user_id, post_id=post_id).first()

        if not like:
            # Already unliked (race condition or user never liked)
            db.session.refresh(post)
            return jsonify(
                {"message": "Post not liked", "likes_count": post.likes_count}
            ), 200

        db.session.delete(like)

        # Use database-level decrement to avoid race conditions
        # Use greatest() to ensure count never goes below 0
        db.session.execute(
            update(Post)
            .where(Post.id == post_id)
            .values(
                likes_count=func.greatest(func.coalesce(Post.likes_count, 0) - 1, 0)
            )
        )
        db.session.commit()

        # Centralized cache invalidation
        invalidate_cache(model="Like", operation="delete", instance=like)

        # Refresh to get updated count
        db.session.refresh(post)

        # Broadcast real-time content update to all viewers
        try:
            from app.services.content_update_service import get_content_update_service

            content_service = get_content_update_service()
            content_service.publish_like_update(
                content_type="post",
                content_id=post_id,
                likes_count=post.likes_count,
                is_liked_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast unlike update: {broadcast_error}")

        # Send content update to post owner via notification system (silent notification)
        try:
            from app.services.notification_service import get_notification_service

            notification_service = get_notification_service()
            # Publish silent content update directly (no DB notification needed for unlike)
            notification_service.publish_notification(
                post.user_id,
                {
                    "type": "_content_update",  # Internal type (not displayed)
                    "post_id": post_id,
                    "content_update": {
                        "likes_count": post.likes_count,
                        "comments_count": post.comments_count,
                    },
                },
            )
        except Exception as notify_error:
            logger.error(f"Failed to send unlike content update: {notify_error}")

        return jsonify(
            {"message": "Post unliked successfully", "likes_count": post.likes_count}
        ), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to unlike post {post_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to unlike post"}), 500


@posts_bp.route("/comments/<int:comment_id>", methods=["DELETE"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_DELETION"))
@jwt_required()
def delete_comment(comment_id):
    user_id = int(get_jwt_identity())
    comment = Comment.query.get(comment_id)

    if not comment:
        return jsonify({"error": "Comment not found"}), 404

    if comment.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    try:
        if comment.post_id:
            # Use database-level decrement to avoid race conditions
            db.session.execute(
                update(Post)
                .where(Post.id == comment.post_id)
                .values(
                    comments_count=func.greatest(
                        func.coalesce(Post.comments_count, 0) - 1, 0
                    )
                )
            )

        db.session.delete(comment)
        db.session.commit()

        # Centralized cache invalidation
        invalidate_cache(model="Comment", operation="delete", instance=comment)
        return jsonify({"message": "Comment deleted successfully"}), 200
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete comment {comment_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to delete comment"}), 500
