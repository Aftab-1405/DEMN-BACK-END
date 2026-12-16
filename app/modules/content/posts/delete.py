import logging
import os

from flask import current_app, jsonify
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update

from app.extensions import get_rate_limit, limiter
from app.models import Post, User, db
from app.services.cache_invalidation_service import invalidate_cache

from ..policy import MSG_POST_NOT_FOUND
from .blueprint import posts_bp

logger = logging.getLogger(__name__)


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
