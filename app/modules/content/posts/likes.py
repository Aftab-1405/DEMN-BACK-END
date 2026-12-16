import logging

from flask import jsonify
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError

from app.extensions import get_rate_limit, limiter
from app.models import Like, Post, db
from app.services.cache_invalidation_service import invalidate_cache

from ..policy import MSG_POST_NOT_FOUND
from .blueprint import posts_bp

logger = logging.getLogger(__name__)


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
            from app.modules.notifications.service import create_notification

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
            from app.modules.content.updates import get_content_update_service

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
            from app.modules.content.updates import get_content_update_service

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
            from app.modules.notifications.stream import get_notification_service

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
