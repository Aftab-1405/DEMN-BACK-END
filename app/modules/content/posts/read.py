from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy.orm import joinedload

from app.extensions import cache, get_rate_limit, limiter
from app.models import FactCheck, Like, Post

from ..feeds import public_feed
from ..policy import (
    MSG_POST_NOT_FOUND,
)
from .blueprint import posts_bp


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

    return jsonify(public_feed(Post, int(get_jwt_identity()), page, per_page)), 200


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
