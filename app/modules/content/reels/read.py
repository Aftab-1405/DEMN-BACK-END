from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy.orm import joinedload

from app.extensions import cache, get_rate_limit, limiter
from app.models import FactCheck, Like, Reel

from ..feeds import public_feed
from .blueprint import reels_bp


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

    return jsonify(public_feed(Reel, int(get_jwt_identity()), page, per_page)), 200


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
