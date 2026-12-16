import logging

from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update
from sqlalchemy.orm import joinedload

from app.extensions import cache, get_rate_limit, limiter, redis_client
from app.middleware.security import sanitize_request_data
from app.models import Comment, Post, db
from app.modules.content.moderation import get_moderation_service
from app.modules.content.suggestions import get_default_comment_suggestions
from app.services.cache_invalidation_service import invalidate_cache
from app.tasks import generate_comment_suggestions_task
from app.utils.cache_keys import (
    comment_suggestions_cache_key,
)

from ..policy import (
    COMMENT_SUGGESTION_PROCESSING_TTL,
    MAX_COMMENT_LENGTH,
    MSG_POST_NOT_FOUND,
)
from .blueprint import posts_bp

logger = logging.getLogger(__name__)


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
            from app.modules.content.moderation import normalize_violations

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

        from app.modules.notifications.service import create_notification

        create_notification(
            user_id=post.user_id,
            actor_id=user_id,
            notification_type="comment",
            post_id=post_id,
            comment_id=comment.id,
        )

        # Broadcast real-time content update to all viewers
        try:
            from app.modules.content.updates import get_content_update_service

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
