"""
Analytics API endpoints for creator insights and platform statistics
"""

import logging

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import cache, get_rate_limit, limiter

from . import service

analytics_bp = Blueprint("analytics", __name__)
logger = logging.getLogger(__name__)


def make_user_analytics_cache_key(user_id=None, *_args, **_kwargs):
    """Generate cache key prefix for /api/analytics/user/<user_id> endpoint"""
    if user_id is None:
        user_id = request.view_args.get("user_id") if request.view_args else "unknown"
    current_user_id = get_jwt_identity() or "anonymous"
    days = request.args.get("days", 30, type=int)
    return f"analytics:user:{user_id}:viewer:{current_user_id}:days={days}"


def make_user_growth_analytics_cache_key(user_id=None, *_args, **_kwargs):
    """Generate cache key prefix for /api/analytics/user/<user_id>/growth endpoint"""
    if user_id is None:
        user_id = request.view_args.get("user_id") if request.view_args else "unknown"
    current_user_id = get_jwt_identity() or "anonymous"
    days = request.args.get("days", 30, type=int)
    return f"analytics:growth:{user_id}:viewer:{current_user_id}:days={days}"


@analytics_bp.route("/user/<int:user_id>", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_ANALYTICS"))
@cache.cached(timeout=60, key_prefix=make_user_analytics_cache_key)
def get_user_analytics(user_id):
    """
    Get comprehensive analytics for a specific user

    Query params:
        - days: Number of days to analyze (default: 30)
    """
    try:
        current_user_id = int(get_jwt_identity())

        # Only allow users to view their own analytics
        if current_user_id != user_id:
            return jsonify({"success": False, "error": "Unauthorized access"}), 403

        # Get time range
        days = request.args.get("days", 30, type=int)
        return jsonify(service.user_summary(user_id, days)), 200

    except Exception as e:
        logger.error(f"Error getting user analytics: {str(e)}", exc_info=True)
        return jsonify({"success": False, "error": "Failed to get analytics"}), 500


@analytics_bp.route("/user/<int:user_id>/growth", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_ANALYTICS"))
@cache.cached(timeout=60, key_prefix=make_user_growth_analytics_cache_key)
def get_growth_analytics(user_id):
    """
    Get growth analytics over time (daily breakdown)

    Query params:
        - days: Number of days (default: 30)
    """
    try:
        current_user_id = int(get_jwt_identity())

        if current_user_id != user_id:
            return jsonify({"success": False, "error": "Unauthorized access"}), 403

        days = request.args.get("days", 30, type=int)
        return jsonify(service.growth(user_id, days)), 200

    except Exception as e:
        logger.error(f"Error getting growth analytics: {str(e)}", exc_info=True)
        return jsonify({"success": False, "error": "Failed to get growth data"}), 500


@analytics_bp.route("/platform", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_ANALYTICS"))
@cache.cached(timeout=60, key_prefix="analytics:platform")
def get_platform_analytics():
    """
    Get overall platform statistics (public)
    """
    try:
        return jsonify(service.platform_summary()), 200

    except Exception as e:
        logger.error(f"Error getting platform analytics: {str(e)}", exc_info=True)
        return jsonify(
            {"success": False, "error": "Failed to get platform statistics"}
        ), 500


@analytics_bp.route("/trending", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_ANALYTICS"))
@cache.cached(timeout=60, key_prefix="analytics:trending", query_string=True)
def get_trending_content():
    """
    Get trending content based on engagement

    Query params:
        - type: 'post' or 'reel' or 'all' (default: all)
        - limit: Number of results (default: 10)
    """
    try:
        content_type = request.args.get("type", "all")
        limit = request.args.get("limit", 10, type=int)
        return jsonify(service.trending_content(content_type, limit)), 200

    except Exception as e:
        logger.error(f"Error getting trending content: {str(e)}", exc_info=True)
        return jsonify(
            {"success": False, "error": "Failed to get trending content"}
        ), 500


@analytics_bp.route("/fact-check-stats", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_ANALYTICS"))
@cache.cached(timeout=60, key_prefix="analytics:fact_check", query_string=True)
def get_fact_check_stats():
    """
    Get detailed fact-checking statistics

    Query params:
        - days: Number of days (default: 30)
    """
    try:
        days = request.args.get("days", 30, type=int)
        return jsonify(service.fact_check_stats(days)), 200

    except Exception as e:
        logger.error(f"Error getting fact-check stats: {str(e)}", exc_info=True)
        return jsonify(
            {"success": False, "error": "Failed to get fact-check statistics"}
        ), 500
