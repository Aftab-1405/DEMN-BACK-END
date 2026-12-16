from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import cache, get_rate_limit, limiter
from app.models import User, db

from . import feeds

social_bp = Blueprint("social", __name__)


def _get_pagination_params(default_per_page=12, max_per_page=100):
    """Normalize pagination values so cache keys and queries stay in sync."""
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", default_per_page, type=int)

    # Enforce sane bounds
    page = max(1, page or 1)
    per_page = min(max(1, per_page or default_per_page), max_per_page)

    return page, per_page


@social_bp.route("/follow/<username>", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_ACTIONS"))
@jwt_required()
def follow_user(username):
    """Follow a user"""
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)

    if not current_user:
        return jsonify({"error": "User not found"}), 404

    user_to_follow = User.query.filter_by(username=username).first()

    if not user_to_follow:
        return jsonify({"error": "User to follow not found"}), 404

    if user_to_follow.id == user_id:
        return jsonify({"error": "Cannot follow yourself"}), 400

    if current_user.is_following(user_to_follow):
        return jsonify({"message": "Already following this user"}), 200

    try:
        current_user.follow(user_to_follow)
        db.session.commit()

        # Centralized cache invalidation - invalidate both users' profile caches
        from app.services.cache_invalidation_service import invalidate_cache

        invalidate_cache(
            model="User",
            operation="update",
            instance=current_user,
            changed_fields=["following_count"],
            additional_patterns=[f"user_profile:{username}:*"],
        )
        invalidate_cache(
            model="User",
            operation="update",
            instance=user_to_follow,
            changed_fields=["followers_count"],
        )

        # Create follow notification for the user being followed
        try:
            from app.modules.notifications.service import create_notification

            create_notification(
                user_id=user_to_follow.id,
                actor_id=user_id,
                notification_type="follow",
            )
        except Exception as notif_error:
            import logging

            logger = logging.getLogger(__name__)
            logger.error(f"Failed to create follow notification: {notif_error}")

        return jsonify(
            {"message": f"Successfully followed {username}", "is_following": True}
        ), 200

    except Exception as e:
        db.session.rollback()
        import logging

        logger = logging.getLogger(__name__)
        logger.error(f"Failed to follow user {username}: {e}", exc_info=True)
        return jsonify({"error": "Failed to follow user"}), 500


@social_bp.route("/unfollow/<username>", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_ACTIONS"))
@jwt_required()
def unfollow_user(username):
    """Unfollow a user"""
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)

    if not current_user:
        return jsonify({"error": "User not found"}), 404

    user_to_unfollow = User.query.filter_by(username=username).first()

    if not user_to_unfollow:
        return jsonify({"error": "User to unfollow not found"}), 404

    if not current_user.is_following(user_to_unfollow):
        return jsonify({"message": "Not following this user"}), 200

    try:
        current_user.unfollow(user_to_unfollow)
        db.session.commit()

        # Centralized cache invalidation - invalidate both users' profile caches
        from app.services.cache_invalidation_service import invalidate_cache

        invalidate_cache(
            model="User",
            operation="update",
            instance=current_user,
            changed_fields=["following_count"],
            additional_patterns=[f"user_profile:{username}:*"],
        )
        invalidate_cache(
            model="User",
            operation="update",
            instance=user_to_unfollow,
            changed_fields=["followers_count"],
        )

        return jsonify(
            {"message": f"Successfully unfollowed {username}", "is_following": False}
        ), 200

    except Exception as e:
        db.session.rollback()
        import logging

        logger = logging.getLogger(__name__)
        logger.error(f"Failed to unfollow user {username}: {e}", exc_info=True)
        return jsonify({"error": "Failed to unfollow user"}), 500


def make_followers_cache_key(username):
    """Generate cache key prefix for /api/social/followers/<username> endpoint"""
    page, per_page = _get_pagination_params(default_per_page=4)
    return f"social_followers:{username}:page={page}:per_page={per_page}"


@social_bp.route("/followers/<username>", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_LOOKUPS"))
@cache.cached(timeout=60, key_prefix=make_followers_cache_key)
def get_followers(username):
    """Get user's followers"""
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": "User not found"}), 404

    page, per_page = _get_pagination_params(default_per_page=4)

    followers_pagination = user.followers.paginate(
        page=page, per_page=per_page, error_out=False
    )

    followers = [follower.to_dict() for follower in followers_pagination.items]

    return jsonify(
        {
            "followers": followers,
            "total": followers_pagination.total,
            "pages": followers_pagination.pages,
            "current_page": page,
        }
    ), 200


def make_following_cache_key(username):
    """Generate cache key prefix for /api/social/following/<username> endpoint"""
    page, per_page = _get_pagination_params(default_per_page=4)
    return f"social_following:{username}:page={page}:per_page={per_page}"


@social_bp.route("/following/<username>", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_LOOKUPS"))
@cache.cached(timeout=60, key_prefix=make_following_cache_key)
def get_following(username):
    """Get users that a user is following"""
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": "User not found"}), 404

    page, per_page = _get_pagination_params(default_per_page=4)

    following_pagination = user.followed.paginate(
        page=page, per_page=per_page, error_out=False
    )

    following = [followed.to_dict() for followed in following_pagination.items]

    return jsonify(
        {
            "following": following,
            "total": following_pagination.total,
            "pages": following_pagination.pages,
            "current_page": page,
        }
    ), 200


def make_social_feed_cache_key():
    """Generate cache key prefix for /api/social/feed endpoint including user_id for personalized data"""
    page, per_page = _get_pagination_params(default_per_page=12)
    user_key = "anonymous"
    user_id = get_jwt_identity()
    if user_id:
        user_key = str(user_id)
    return f"social_feed:{user_key}:page={page}:per_page={per_page}"


@social_bp.route("/feed", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_FEED"))
@jwt_required()
@cache.cached(timeout=60, key_prefix=make_social_feed_cache_key)
def get_feed():
    """Get personalized feed from followed users (OPTIMIZED N+1)"""
    user_id = int(get_jwt_identity())
    current_user = User.query.get(user_id)

    if not current_user:
        return jsonify({"error": "User not found"}), 404

    page, per_page = _get_pagination_params(default_per_page=12)

    feed_items, total_count = feeds.following_feed(user_id, page, per_page)

    return jsonify(
        {
            "feed": feed_items,
            "total": total_count,
            "pages": (total_count + per_page - 1) // per_page,
            "current_page": page,
        }
    ), 200


def make_social_explore_cache_key():
    """Generate cache key prefix for /api/social/explore endpoint including user_id for personalized data"""
    page, per_page = _get_pagination_params(default_per_page=12)
    user_key = "anonymous"
    user_id = get_jwt_identity()
    if user_id:
        user_key = str(user_id)
    return f"social_explore:{user_key}:page={page}:per_page={per_page}"


@social_bp.route("/explore", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_FEED"))
@cache.cached(timeout=60, key_prefix=make_social_explore_cache_key)
def get_explore():
    """Get explore page with trending content (OPTIMIZED N+1) - Requires authentication"""
    page, per_page = _get_pagination_params(default_per_page=12)

    # Get current user
    current_user_id = int(get_jwt_identity())

    explore_items, total_count = feeds.explore_feed(current_user_id, page, per_page)

    return jsonify(
        {
            "explore": explore_items,
            "total": total_count,
            "pages": (total_count + per_page - 1) // per_page,
            "current_page": page,
        }
    ), 200
