import logging
import os
import uuid

from app import cache, get_rate_limit, limiter, redis_client
from app.middleware.security import sanitize_request_data
from app.models import Comment, FactCheck, Like, Reel, User, db
from app.services.cache_invalidation_service import invalidate_cache
from app.services.comment_suggestion_service import get_default_comment_suggestions
from app.services.content_moderation_service import get_moderation_service
from app.tasks import generate_comment_suggestions_task
from app.utils.cache_keys import comment_suggestions_cache_key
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
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

logger = logging.getLogger(__name__)

reels_bp = Blueprint("reels", __name__)

# Industry standard limits
MAX_CAPTION_LENGTH = 2200  # Instagram standard
MAX_COMMENT_LENGTH = 8000  # Facebook/Instagram max for discussion

DB_POLL_THRESHOLD = 10  # Reduced from 30 to 10 for faster fallback
HEARTBEAT_INTERVAL = 5  # Send heartbeat every 5 iterations (0.5 seconds)
COMMENT_SUGGESTION_PROCESSING_TTL = 300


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


def make_reels_feed_cache_key():
    """Generate cache key prefix for /api/reels/ endpoint including user_id for personalized data"""
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(max(1, request.args.get("per_page", 20, type=int)), 100)
    user_id = get_jwt_identity() or "anonymous"
    return f"reels_feed:{user_id}:page={page}:per_page={per_page}"


@reels_bp.route("/", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_REELS_FEED"))
@jwt_required()
@cache.cached(timeout=60, key_prefix=make_reels_feed_cache_key)
def get_reels():
    """Get reels feed (OPTIMIZED & CACHED) - Requires authentication"""
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(
        max(1, request.args.get("per_page", 20, type=int)), 100
    )  # Cap at 100

    reels_pagination = (
        Reel.query.options(joinedload(Reel.author))
        .filter(Reel.verification_status != "pending")
        .order_by(Reel.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    reels_items = reels_pagination.items

    current_user_id = int(get_jwt_identity())

    liked_reel_ids = set()
    fact_checks_map = {}

    if reels_items:
        reel_ids = [r.id for r in reels_items]

        likes = Like.query.filter(
            Like.user_id == current_user_id, Like.reel_id.in_(reel_ids)
        ).all()
        liked_reel_ids = {like.reel_id for like in likes}

        # BATCH FETCH FACT CHECKS (The Optimization)
        fact_checks = (
            FactCheck.query.filter(FactCheck.reel_id.in_(reel_ids))
            .order_by(FactCheck.created_at.asc())
            .all()
        )

        for fc in fact_checks:
            fact_checks_map[fc.reel_id] = fc

    reels_data = []
    for reel in reels_items:
        is_liked = reel.id in liked_reel_ids
        fact_check_obj = fact_checks_map.get(reel.id)

        reels_data.append(
            reel.to_dict(
                current_user_id=current_user_id,
                is_liked=is_liked,
                fact_check=fact_check_obj,
            )
        )

    return jsonify(
        {
            "reels": reels_data,
            "total": reels_pagination.total,
            "pages": reels_pagination.pages,
            "current_page": page,
        }
    ), 200


def make_reel_cache_key():
    """Generate cache key prefix for /api/reels/<reel_id> endpoint including user_id for personalized data"""
    reel_id = request.view_args.get("reel_id")
    user_id = get_jwt_identity() or "anonymous"
    return f"reel:{reel_id}:user:{user_id}"


@reels_bp.route("/<int:reel_id>", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_REEL_LOOKUP"))
@jwt_required()
@cache.cached(timeout=120, key_prefix=make_reel_cache_key)
def get_reel(reel_id):
    """Get a specific reel (CACHED) - Requires authentication"""
    current_user_id = int(get_jwt_identity())

    reel = Reel.query.options(joinedload(Reel.author)).filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    # Check if current user liked this reel
    is_liked = (
        Like.query.filter_by(user_id=current_user_id, reel_id=reel_id).first()
        is not None
    )

    # Get fact check data if available
    fact_check = FactCheck.query.filter_by(reel_id=reel_id).first()

    return jsonify(
        {
            "reel": reel.to_dict(
                current_user_id=current_user_id,
                is_liked=is_liked,
                fact_check=fact_check,
            )
        }
    ), 200


@reels_bp.route("/<int:reel_id>/processing-status/stream", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_STATUS_CHECK"))
def reel_processing_stream(reel_id):
    import json

    from flask import Response, stream_with_context
    from flask_jwt_extended import verify_jwt_in_request

    token = request.args.get("token")
    if not token:
        return jsonify({"error": "Missing authentication token"}), 401

    try:
        verify_jwt_in_request(optional=False, locations=["query_string"])
        user_id = int(get_jwt_identity())

        reel = Reel.query.get(reel_id)
        if not reel:
            return jsonify({"error": "Reel not found"}), 404
        if reel.user_id != user_id:
            return jsonify({"error": "Unauthorized"}), 403

        logger.info(
            f"[SSE] User {user_id} connected to reel {reel_id} processing stream"
        )
    except Exception as e:
        logger.error(f"[SSE] Authentication failed: {e}")
        return jsonify({"error": "Invalid authentication token"}), 401

    def generate():
        from app.services.processing_status_service import get_processing_status_service

        progress_map = {
            "pending": {
                "progress": 5,
                "message": "Reel queued for processing...",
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
                "message": "Extracting content from video...",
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
            reel.processing_status,
            {"progress": 50, "message": "Processing...", "step": ""},
        )

        initial_data = {
            "type": "connected",
            "reel_id": reel_id,
            "processing_status": reel.processing_status,
            "verification_status": reel.verification_status,
            "progress": progress_info["progress"],
            "message": progress_info["message"],
            "step": progress_info["step"],
        }
        yield f"data: {json.dumps(initial_data)}\n\n".encode()

        processing_service = get_processing_status_service()
        pubsub = processing_service.subscribe_to_content("reel", reel_id)

        if not pubsub:
            return

        last_status = reel.processing_status
        last_verification = reel.verification_status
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
                        db.session.expire(reel)
                        current_reel = Reel.query.get(reel_id)

                        if current_reel:
                            current_status = current_reel.processing_status
                            current_verification = current_reel.verification_status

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
                                    "reel_id": reel_id,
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


@reels_bp.route("/<int:reel_id>", methods=["DELETE"])
@limiter.limit(get_rate_limit("RATELIMIT_REEL_DELETION"))
@jwt_required()
def delete_reel(reel_id):
    """Delete a reel (only the owner can delete their reel)"""
    current_user_id = int(get_jwt_identity())

    reel = Reel.query.filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    # Check if the current user is the owner of the reel
    if reel.user_id != current_user_id:
        return jsonify({"error": "Unauthorized to delete this reel"}), 403

    try:
        # Delete the video file from storage
        if reel.video_url:
            # Extract the relative path from video_url (e.g., '/static/uploads/videos/filename.mp4')
            video_path = reel.video_url.lstrip("/")
            full_path = os.path.join(current_app.root_path, video_path)

            if os.path.exists(full_path):
                os.remove(full_path)
                logger.info(f"🗑️  Deleted video file: {full_path}")

        # Delete associated fact checks
        FactCheck.query.filter_by(reel_id=reel_id).delete()

        # Delete associated likes
        Like.query.filter_by(reel_id=reel_id).delete()

        # Delete associated comments
        Comment.query.filter_by(reel_id=reel_id).delete()

        # Delete the reel itself
        db.session.delete(reel)

        # Decrement user's posts count
        db.session.execute(
            update(User)
            .where(User.id == current_user_id)
            .values(
                posts_count=func.greatest(func.coalesce(User.posts_count, 1) - 1, 0)
            )
        )

        db.session.commit()

        # Invalidate cache
        invalidate_cache(model="Reel", operation="delete", instance=reel)

        logger.info(
            f"✅ Reel #{reel_id} deleted successfully by user #{current_user_id}"
        )

        return jsonify({"message": "Reel deleted successfully"}), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"❌ Failed to delete reel #{reel_id}: {str(e)}", exc_info=True)
        return jsonify({"error": "Failed to delete reel"}), 500


@reels_bp.route("/<int:reel_id>/comments", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_CREATION"))
@jwt_required()
def add_comment(reel_id):
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    data = sanitize_request_data(request.get_json() or {})
    text = data.get("text", "").strip()

    if not text:
        return jsonify({"error": "Comment text is required"}), 400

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
        comment = Comment(user_id=user_id, reel_id=reel_id, text=text)
        db.session.add(comment)
        db.session.execute(
            update(Reel)
            .where(Reel.id == reel_id)
            .values(comments_count=func.coalesce(Reel.comments_count, 0) + 1)
        )
        db.session.commit()

        invalidate_cache(model="Comment", operation="create", instance=comment)

        from app.routes.notifications import create_notification

        create_notification(
            user_id=reel.user_id,
            actor_id=user_id,
            notification_type="comment",
            reel_id=reel_id,
            comment_id=comment.id,
        )

        # Broadcast real-time content update to all viewers
        try:
            from app.services.content_update_service import get_content_update_service

            content_service = get_content_update_service()
            # Refresh reel to get updated comment count
            db.session.refresh(reel)
            content_service.publish_comment_update(
                content_type="reel",
                content_id=reel_id,
                comments_count=reel.comments_count,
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


def make_reel_comments_cache_key():
    """Generate cache key prefix for /api/reels/<reel_id>/comments endpoint"""
    reel_id = request.view_args.get("reel_id")
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(max(1, request.args.get("per_page", 20, type=int)), 100)
    user_id = get_jwt_identity() or "anonymous"
    return f"reel_comments:{reel_id}:user:{user_id}:page={page}:per_page={per_page}"


@reels_bp.route("/<int:reel_id>/comments", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_LOOKUP"))
@jwt_required()
@cache.cached(timeout=60, key_prefix=make_reel_comments_cache_key)
def get_comments(reel_id):
    reel = Reel.query.get(reel_id)
    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(max(1, request.args.get("per_page", 20, type=int)), 100)

    comments_pagination = (
        Comment.query.options(joinedload(Comment.author))
        .filter_by(reel_id=reel_id)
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


@reels_bp.route("/<int:reel_id>/comment-suggestions", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_SUGGESTIONS"))
@jwt_required()
def get_comment_suggestions(reel_id):
    reel = Reel.query.get(reel_id)
    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    cache_key = comment_suggestions_cache_key(reel_id, "reel")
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
            args=[reel_id, "reel"], queue="fact_checking"
        )
        task_id = async_result.id
        redis_client.set(task_key, task_id, ex=COMMENT_SUGGESTION_PROCESSING_TTL)

    fallback = []
    if not (reel.caption or "").strip():
        fallback = get_default_comment_suggestions("reel")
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


@reels_bp.route("/<int:reel_id>/like", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LIKE_ACTIONS"))
@jwt_required()
def like_reel(reel_id):
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    try:
        like = Like(user_id=user_id, reel_id=reel_id)
        db.session.add(like)

        db.session.execute(
            update(Reel)
            .where(Reel.id == reel_id)
            .values(likes_count=func.coalesce(Reel.likes_count, 0) + 1)
        )
        db.session.commit()

        invalidate_cache(model="Like", operation="create", instance=like)

        try:
            from app.routes.notifications import create_notification

            create_notification(
                user_id=reel.user_id,
                actor_id=user_id,
                notification_type="like",
                reel_id=reel_id,
            )
        except Exception as notif_error:
            logger.error(f"Failed to create like notification: {notif_error}")

        db.session.refresh(reel)

        # Broadcast real-time content update to all viewers
        try:
            from app.services.content_update_service import get_content_update_service

            content_service = get_content_update_service()
            content_service.publish_like_update(
                content_type="reel",
                content_id=reel_id,
                likes_count=reel.likes_count,
                is_liked_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast like update: {broadcast_error}")

        return jsonify(
            {"message": "Reel liked successfully", "likes_count": reel.likes_count}
        ), 201

    except IntegrityError:
        db.session.rollback()
        db.session.refresh(reel)
        return jsonify(
            {"message": "Reel already liked", "likes_count": reel.likes_count}
        ), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to like reel {reel_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to like reel"}), 500


@reels_bp.route("/<int:reel_id>/unlike", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LIKE_ACTIONS"))
@jwt_required()
def unlike_reel(reel_id):
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    try:
        like = Like.query.filter_by(user_id=user_id, reel_id=reel_id).first()

        if not like:
            db.session.refresh(reel)
            return jsonify(
                {"message": "Reel not liked", "likes_count": reel.likes_count}
            ), 200

        db.session.delete(like)

        db.session.execute(
            update(Reel)
            .where(Reel.id == reel_id)
            .values(
                likes_count=func.greatest(func.coalesce(Reel.likes_count, 0) - 1, 0)
            )
        )
        db.session.commit()

        invalidate_cache(model="Like", operation="delete", instance=like)

        db.session.refresh(reel)

        # Broadcast real-time content update to all viewers
        try:
            from app.services.content_update_service import get_content_update_service

            content_service = get_content_update_service()
            content_service.publish_like_update(
                content_type="reel",
                content_id=reel_id,
                likes_count=reel.likes_count,
                is_liked_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast unlike update: {broadcast_error}")

        # Send content update to reel owner via notification system (silent notification)
        try:
            from app.services.notification_service import get_notification_service

            notification_service = get_notification_service()
            # Publish silent content update directly (no DB notification needed for unlike)
            notification_service.publish_notification(
                reel.user_id,
                {
                    "type": "_content_update",  # Internal type (not displayed)
                    "reel_id": reel_id,
                    "content_update": {
                        "likes_count": reel.likes_count,
                        "comments_count": reel.comments_count,
                    },
                },
            )
        except Exception as notify_error:
            logger.error(f"Failed to send unlike content update: {notify_error}")

        return jsonify(
            {"message": "Reel unliked successfully", "likes_count": reel.likes_count}
        ), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to unlike reel {reel_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to unlike reel"}), 500


@reels_bp.route("/comments/<int:comment_id>", methods=["DELETE"])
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
        if comment.reel_id:
            db.session.execute(
                update(Reel)
                .where(Reel.id == comment.reel_id)
                .values(
                    comments_count=func.greatest(
                        func.coalesce(Reel.comments_count, 0) - 1, 0
                    )
                )
            )

        db.session.delete(comment)
        db.session.commit()

        invalidate_cache(model="Comment", operation="delete", instance=comment)
        return jsonify({"message": "Comment deleted successfully"}), 200
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete comment {comment_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to delete comment"}), 500


# ==========================================================================
# REEL AI CHAT ENDPOINTS
# ==========================================================================


@reels_bp.route("/<int:reel_id>/chat", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_CREATION"))  # Reuse comment rate limit
@jwt_required()
def reel_chat(reel_id):
    """
    Chat with AI about a specific reel.

    Request body:
    {
        "message": "User's question about the reel",
        "history": [
            {"role": "user", "content": "Previous question"},
            {"role": "assistant", "content": "Previous answer"}
        ]
    }
    """
    from app.services.reel_chat_service import get_reel_chat_service

    # Get reel with fact check data
    reel = Reel.query.options(joinedload(Reel.author)).filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    # Get request data
    data = sanitize_request_data(request.get_json() or {})
    message = data.get("message", "").strip()
    history = data.get("history", [])

    if not message:
        return jsonify({"error": "Message is required"}), 400

    # Validate message length (reuse comment length limit)
    if len(message) > MAX_COMMENT_LENGTH:
        return jsonify(
            {
                "error": f"Message too long. Maximum {MAX_COMMENT_LENGTH} characters allowed",
                "max_length": MAX_COMMENT_LENGTH,
            }
        ), 400

    # Validate history format
    if not isinstance(history, list):
        return jsonify({"error": "History must be an array"}), 400

    # Limit history to prevent context overflow
    history = history[-10:]  # Keep only last 10 exchanges

    try:
        # Get fact check for context
        fact_check = FactCheck.query.filter_by(reel_id=reel_id).first()

        # Build reel data for chat service
        reel_data = {
            "id": reel.id,
            "caption": reel.caption or "",
            "verification_status": reel.verification_status,
            "processing_status": reel.processing_status,
            "extracted_text": fact_check.extracted_text if fact_check else "",
            "author": {
                "username": reel.author.username if reel.author else "Unknown",
            },
            "fact_check": fact_check.to_dict() if fact_check else None,
        }

        # Get chat service and generate response
        chat_service = get_reel_chat_service()
        response = chat_service.chat(
            reel_data=reel_data,
            user_message=message,
            conversation_history=history,
        )

        if response.get("success"):
            return jsonify(
                {
                    "success": True,
                    "response": response.get("response", ""),
                    "reel_id": reel_id,
                }
            ), 200
        else:
            logger.error(
                f"Chat service error for reel {reel_id}: {response.get('error')}"
            )
            return jsonify(
                {
                    "error": "Failed to generate response",
                    "message": response.get(
                        "error", "AI service temporarily unavailable"
                    ),
                }
            ), 500

    except Exception as e:
        logger.error(f"Chat endpoint error for reel {reel_id}: {str(e)}", exc_info=True)
        return jsonify(
            {
                "error": "Chat service error",
                "message": "Unable to process your message. Please try again.",
            }
        ), 500


@reels_bp.route("/<int:reel_id>/chat/insights", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_REEL_LOOKUP"))  # Reuse lookup rate limit
@jwt_required()
def reel_chat_insights(reel_id):
    """
    Get quick AI insights and suggested questions for a reel.
    Called when user opens the chat panel.
    """
    from app.services.reel_chat_service import get_reel_chat_service

    # Get reel with fact check data
    reel = Reel.query.options(joinedload(Reel.author)).filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    try:
        # Get fact check for context
        fact_check = FactCheck.query.filter_by(reel_id=reel_id).first()

        # Build reel data for chat service
        reel_data = {
            "id": reel.id,
            "caption": reel.caption or "",
            "verification_status": reel.verification_status,
            "processing_status": reel.processing_status,
            "extracted_text": fact_check.extracted_text if fact_check else "",
            "author": {
                "username": reel.author.username if reel.author else "Unknown",
            },
            "fact_check": fact_check.to_dict() if fact_check else None,
        }

        # Get chat service and generate insights
        chat_service = get_reel_chat_service()
        insights = chat_service.get_quick_insights(reel_data)

        if insights.get("success"):
            return jsonify(
                {
                    "success": True,
                    "summary": insights.get("summary", ""),
                    "suggested_questions": insights.get("suggested_questions", []),
                    "reel_id": reel_id,
                }
            ), 200
        else:
            # Return default insights on error
            logger.warning(
                f"Insights generation failed for reel {reel_id}: {insights.get('error')}"
            )
            return jsonify(
                {
                    "success": True,
                    "summary": "Ask me anything about this reel!",
                    "suggested_questions": [
                        "What is this reel about?",
                        "Has this content been fact-checked?",
                        "Are there any disputed claims?",
                    ],
                    "reel_id": reel_id,
                    "fallback": True,
                }
            ), 200

    except Exception as e:
        logger.error(
            f"Insights endpoint error for reel {reel_id}: {str(e)}", exc_info=True
        )
        # Return default insights on error
        return jsonify(
            {
                "success": True,
                "summary": "Ask me anything about this reel!",
                "suggested_questions": [
                    "What is this reel about?",
                    "Has this content been fact-checked?",
                    "Are there any disputed claims?",
                ],
                "reel_id": reel_id,
                "fallback": True,
            }
        ), 200
