import logging
import sys

from app.extensions import cache, get_rate_limit, limiter
from app.models import FactCheck, Post, Reel, User, db
from app.services.cache_invalidation_service import invalidate_cache
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update

# Configure logger for fact-check
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

fact_check_bp = Blueprint("fact_check", __name__)


@fact_check_bp.route("/post/<int:post_id>", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_FACT_CHECK"))  # Limit fact-check requests
def check_post(post_id):
    """
    Trigger fact-checking for a post.
    [!!! UPDATED !!!] Now uses Celery task queue instead of threading.
    """
    user_id = int(get_jwt_identity())
    post = Post.query.get(post_id)

    if not post:
        return jsonify({"error": "Post not found"}), 404

    if post.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    if post.processing_status != "pending":
        return jsonify({"message": "Fact-check already in progress or complete"}), 409

    # Check if Gemini API key is configured
    if not current_app.config.get("GEMINI_API_KEY"):
        logger.error("[FACT-CHECK ERROR] Gemini API key not configured")
        sys.stdout.flush()
        return jsonify({"error": "Fact-checking service not configured"}), 500

    try:
        # Import and dispatch Celery task
        from app.tasks import fact_check_post_task

        # Dispatch task to Celery queue
        task = fact_check_post_task.apply_async(args=[post_id])

        logger.info(
            f"[API] Fact-check for post {post_id} dispatched to Celery. Task ID: {task.id}"
        )
        sys.stdout.flush()

        return jsonify(
            {
                "success": True,
                "message": "Fact-check process started in background.",
                "task_id": task.id,
            }
        ), 202  # 202 Accepted

    except Exception as e:
        logger.error(f"[FACT-CHECK EXCEPTION] {str(e)}", exc_info=True)
        sys.stdout.flush()
        return jsonify({"error": f"Failed to start fact-check: {str(e)}"}), 500


@fact_check_bp.route("/reel/<int:reel_id>", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_FACT_CHECK"))  # Limit fact-check requests
def check_reel(reel_id):
    """
    Trigger fact-checking for a reel.
    [!!! UPDATED !!!] Now uses Celery task queue instead of threading.
    """
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    if reel.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    if reel.processing_status != "pending":
        return jsonify({"message": "Fact-check already in progress or complete"}), 409

    # Check if Gemini API key is configured
    if not current_app.config.get("GEMINI_API_KEY"):
        return jsonify({"error": "Fact-checking service not configured"}), 500

    try:
        # Import and dispatch Celery task
        from app.tasks import fact_check_reel_task

        # Dispatch task to Celery queue
        task = fact_check_reel_task.apply_async(args=[reel_id])

        logger.info(
            f"[API] Fact-check for reel {reel_id} dispatched to Celery. Task ID: {task.id}"
        )
        sys.stdout.flush()

        return jsonify(
            {
                "success": True,
                "message": "Fact-check process started in background.",
                "task_id": task.id,
            }
        ), 202  # 202 Accepted

    except Exception as e:
        logger.error(f"[FACT-CHECK EXCEPTION] {str(e)}", exc_info=True)
        sys.stdout.flush()
        return jsonify({"error": f"Failed to start fact-check: {str(e)}"}), 500


def make_fact_check_status_cache_key():
    """Generate cache key prefix for fact-check status endpoints"""
    # Status is not personalized - same for all viewers
    # Cache key based on post_id/reel_id only (included in function args)
    return "fact_check_status"


@fact_check_bp.route("/post/<int:post_id>/status", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_STATUS_CHECK"))
def get_post_fact_check_status(post_id):
    """
    Get fact-check status for a post (OPTIMIZED - two queries with indexes)
    [!!! UPDATED !!!] Now uses dynamic cache TTL:
    - 15 seconds while processing (fact_check is null or processing_status != 'complete')
    - 3600 seconds (1 hour) after completion (fact_check exists and processing_status = 'complete')
    """
    # Generate cache key
    cache_key = f"fact_check_status:post:{post_id}"

    # Try to get from cache
    cached_data = cache.get(cache_key)
    if cached_data is not None:
        return jsonify(cached_data), 200

    # [OPTIMIZED] Fetch post first (single row lookup with index)
    post = Post.query.filter_by(id=post_id).first()

    if not post:
        return jsonify({"error": "Post not found"}), 404

    # [OPTIMIZED] Fetch latest fact-check using indexed query (idx_factcheck_post, idx_factcheck_created)
    fact_check = (
        FactCheck.query.filter_by(post_id=post_id)
        .order_by(FactCheck.created_at.desc())
        .first()
    )

    # Build response
    response_data = {
        "post_id": post_id,
        "verification_status": post.verification_status,
        "fact_check": fact_check.to_dict() if fact_check else None,
    }

    # Dynamic cache TTL based on processing status
    if post.processing_status == "complete" and fact_check:
        # Fact-check is complete and won't change (unless user deletes post)
        cache_ttl = 3600  # 1 hour
        logger.debug(
            f"[CACHE] Post {post_id} fact-check complete - caching for {cache_ttl}s"
        )
    else:
        # Still processing or no fact-check yet - use short TTL for frequent polling
        cache_ttl = 15  # 15 seconds
        logger.debug(
            f"[CACHE] Post {post_id} still processing - caching for {cache_ttl}s"
        )

    # Cache the response
    cache.set(cache_key, response_data, timeout=cache_ttl)

    return jsonify(response_data), 200


@fact_check_bp.route("/reel/<int:reel_id>/status", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_STATUS_CHECK"))
def get_reel_fact_check_status(reel_id):
    """
    Get fact-check status for a reel (OPTIMIZED - two queries with indexes)
    [!!! UPDATED !!!] Now uses dynamic cache TTL:
    - 15 seconds while processing (fact_check is null or processing_status != 'complete')
    - 3600 seconds (1 hour) after completion (fact_check exists and processing_status = 'complete')
    """
    # Generate cache key
    cache_key = f"fact_check_status:reel:{reel_id}"

    # Try to get from cache
    cached_data = cache.get(cache_key)
    if cached_data is not None:
        return jsonify(cached_data), 200

    # [OPTIMIZED] Fetch reel first (single row lookup with index)
    reel = Reel.query.filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    # [OPTIMIZED] Fetch latest fact-check using indexed query (idx_factcheck_reel, idx_factcheck_created)
    fact_check = (
        FactCheck.query.filter_by(reel_id=reel_id)
        .order_by(FactCheck.created_at.desc())
        .first()
    )

    # Build response
    response_data = {
        "reel_id": reel_id,
        "verification_status": reel.verification_status,
        "fact_check": fact_check.to_dict() if fact_check else None,
    }

    # Dynamic cache TTL based on processing status
    if reel.processing_status == "complete" and fact_check:
        # Fact-check is complete and won't change (unless user deletes reel)
        cache_ttl = 3600  # 1 hour
        logger.debug(
            f"[CACHE] Reel {reel_id} fact-check complete - caching for {cache_ttl}s"
        )
    else:
        # Still processing or no fact-check yet - use short TTL for frequent polling
        cache_ttl = 15  # 15 seconds
        logger.debug(
            f"[CACHE] Reel {reel_id} still processing - caching for {cache_ttl}s"
        )

    # Cache the response
    cache.set(cache_key, response_data, timeout=cache_ttl)

    return jsonify(response_data), 200


@fact_check_bp.route("/post/<int:post_id>/approve", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_FACT_CHECK"))
def approve_post_with_edits(post_id):
    """Approve post after reviewing fact-check results (with or without AI edits)"""
    user_id = int(get_jwt_identity())
    post = Post.query.get(post_id)

    if not post:
        return jsonify({"error": "Post not found"}), 404

    if post.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    data = request.get_json()
    action = data.get(
        "action", "publish_as_is"
    )  # publish_as_is, apply_ai_fix, manual_edit, cancel

    try:
        if action == "publish_as_is":
            # Publish using the latest fact-check result if available.
            latest_fc = (
                FactCheck.query.filter_by(post_id=post_id)
                .order_by(FactCheck.created_at.desc())
                .first()
            )
            old_status = post.verification_status
            if latest_fc and latest_fc.status:
                post.verification_status = latest_fc.status
            else:
                post.verification_status = "unverified"
            db.session.commit()

            # Centralized cache invalidation - include verification_status change for feed cache
            invalidate_cache(
                model="Post",
                operation="update",
                instance=post,
                changed_fields=["verification_status"]
                if old_status != post.verification_status
                else [],
            )
            invalidate_cache(model="FactCheck", operation="update", instance=latest_fc)
            return jsonify(
                {
                    "message": "Post published",
                    "post": post.to_dict(current_user_id=user_id),
                }
            ), 200

        elif action == "apply_ai_fix":
            # Mark as edited and publish
            post.is_edited = True
            old_status = post.verification_status
            post.verification_status = "verified"
            db.session.commit()

            # Centralized cache invalidation - include verification_status change for feed cache
            invalidate_cache(
                model="Post",
                operation="update",
                instance=post,
                changed_fields=["is_edited", "verification_status"]
                if old_status != "verified"
                else ["is_edited"],
            )
            return jsonify(
                {
                    "message": "Post published with AI corrections",
                    "post": post.to_dict(current_user_id=user_id),
                }
            ), 200

        elif action == "cancel":
            # Delete the post and decrement user's posts_count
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

            # Centralized cache invalidation - automatically handles analytics and user profile
            invalidate_cache(model="Post", operation="delete", instance=post)

            return jsonify({"message": "Post cancelled"}), 200

        else:
            return jsonify({"error": "Invalid action"}), 400

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@fact_check_bp.route("/reel/<int:reel_id>/approve", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_FACT_CHECK"))
def approve_reel_with_edits(reel_id):
    """Approve reel after reviewing fact-check results (with or without AI edits)"""
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    if reel.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    data = request.get_json()
    action = data.get("action", "publish_as_is")

    try:
        if action == "publish_as_is":
            latest_fc = (
                FactCheck.query.filter_by(reel_id=reel_id)
                .order_by(FactCheck.created_at.desc())
                .first()
            )
            old_status = reel.verification_status
            if latest_fc and latest_fc.status:
                reel.verification_status = latest_fc.status
            else:
                reel.verification_status = "unverified"
            db.session.commit()

            # Centralized cache invalidation - include verification_status change for feed cache
            invalidate_cache(
                model="Reel",
                operation="update",
                instance=reel,
                changed_fields=["verification_status"]
                if old_status != reel.verification_status
                else [],
            )
            invalidate_cache(model="FactCheck", operation="update", instance=latest_fc)
            return jsonify(
                {
                    "message": "Reel published",
                    "reel": reel.to_dict(current_user_id=user_id),
                }
            ), 200

        elif action == "apply_ai_fix":
            reel.is_edited = True
            old_status = reel.verification_status
            reel.verification_status = "verified"
            db.session.commit()

            # Centralized cache invalidation - include verification_status change for feed cache
            invalidate_cache(
                model="Reel",
                operation="update",
                instance=reel,
                changed_fields=["is_edited", "verification_status"]
                if old_status != "verified"
                else ["is_edited"],
            )
            return jsonify(
                {
                    "message": "Reel published with AI corrections",
                    "reel": reel.to_dict(current_user_id=user_id),
                }
            ), 200

        elif action == "cancel":
            # Delete the reel and decrement user's posts_count
            # Use database-level decrement to avoid race conditions
            db.session.execute(
                update(User)
                .where(User.id == reel.user_id)
                .values(
                    posts_count=func.greatest(func.coalesce(User.posts_count, 0) - 1, 0)
                )
            )
            db.session.delete(reel)
            db.session.commit()

            # Centralized cache invalidation - automatically handles analytics and user profile
            invalidate_cache(model="Reel", operation="delete", instance=reel)

            return jsonify({"message": "Reel cancelled"}), 200

        else:
            return jsonify({"error": "Invalid action"}), 400

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


def make_fact_check_reports_cache_key():
    """Generate cache key prefix for /api/fact-check/my-reports endpoint including user_id for personalized data"""
    user_id = get_jwt_identity()
    if user_id:
        return f"fact_check_reports:{user_id}"
    return "fact_check_reports:anonymous"


@fact_check_bp.route("/my-reports", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_SOCIAL_LOOKUPS"))
@cache.cached(
    timeout=60, key_prefix=make_fact_check_reports_cache_key, query_string=True
)
def get_my_fact_check_reports():
    """
    Get all fact-check reports for the current user
    [!!! UPDATED !!!] Simplified response - only returns essential fields (id, type, caption, status, date)
    No longer returns image_url, video_url, thumbnail_url, or full fact_check object
    """
    user_id = int(get_jwt_identity())

    # Pagination support
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)

    try:
        # [OPTIMIZED] Simplified query - no need to join FactCheck table anymore
        # We only need Post/Reel data (id, type, caption, statuses, created_at)
        from sqlalchemy import literal_column, union_all

        # Posts with type marker - select only needed fields
        posts_query = db.session.query(
            Post.id.label("id"),
            Post.caption.label("caption"),
            Post.verification_status.label("verification_status"),
            Post.processing_status.label("processing_status"),
            Post.created_at.label("created_at"),
            literal_column("'post'").label("content_type"),
        ).filter(
            Post.user_id == user_id,
            Post.processing_status.in_(
                ["processing", "complete"]
            ),  # Only show posts that have been fact-checked
        )

        # Reels with type marker - select only needed fields
        reels_query = db.session.query(
            Reel.id.label("id"),
            Reel.caption.label("caption"),
            Reel.verification_status.label("verification_status"),
            Reel.processing_status.label("processing_status"),
            Reel.created_at.label("created_at"),
            literal_column("'reel'").label("content_type"),
        ).filter(
            Reel.user_id == user_id,
            Reel.processing_status.in_(
                ["processing", "complete"]
            ),  # Only show reels that have been fact-checked
        )

        # Combine and paginate
        combined = union_all(posts_query, reels_query).alias("combined_reports")

        paginated = (
            db.session.query(
                combined.c.id,
                combined.c.caption,
                combined.c.verification_status,
                combined.c.processing_status,
                combined.c.created_at,
                combined.c.content_type,
            )
            .order_by(combined.c.created_at.desc())
            .limit(per_page)
            .offset((page - 1) * per_page)
            .all()
        )

        # Build simplified reports list
        reports = []
        for item in paginated:
            reports.append(
                {
                    "id": item.id,
                    "type": item.content_type,
                    "processing_status": item.processing_status,
                    "verification_status": item.verification_status,
                    "caption": item.caption,
                    "created_at": item.created_at.isoformat(),
                }
            )

        # Get total count
        total_count = db.session.query(combined).count()

        return jsonify(
            {
                "reports": reports,
                "total": total_count,
                "pages": (total_count + per_page - 1) // per_page,
                "current_page": page,
            }
        ), 200

    except Exception as e:
        logger.error(f"[REPORTS ERROR] Failed to fetch reports: {e}")
        return jsonify({"error": "Failed to fetch reports"}), 500


@fact_check_bp.route("/test-gemini", methods=["GET"])
@jwt_required()  # SECURITY: Require authentication
def test_gemini():
    """Test if Gemini API is configured and working (DEBUG ONLY)"""
    # SECURITY: Only allow in development mode
    if not current_app.config.get("DEBUG"):
        return jsonify(
            {"error": "This endpoint is disabled in production for security reasons"}
        ), 403

    api_key = current_app.config.get("GEMINI_API_KEY")

    if not api_key:
        return jsonify(
            {"success": False, "error": "GEMINI_API_KEY not configured"}
        ), 500

    try:
        import google.generativeai as genai

        genai.configure(api_key=api_key)

        # List all available models (without exposing sensitive details)
        available_models = []
        for model in genai.list_models():
            if "generateContent" in model.supported_generation_methods:
                available_models.append(
                    {"name": model.name, "display_name": model.display_name}
                )

        # Try to use the first available model
        if available_models:
            model_name = available_models[0]["name"].replace("models/", "")
            model = genai.GenerativeModel(model_name)
            response = model.generate_content(
                "Say 'API is working' if you can read this."
            )

            return jsonify(
                {
                    "success": True,
                    "message": "Gemini API is configured and working",
                    "models_count": len(available_models),
                    "test_model": model_name,
                    "test_response": response.text,
                }
            ), 200
        else:
            return jsonify({"success": False, "error": "No models available"}), 500

    except Exception as e:
        # SECURITY: Log detailed error server-side, return generic message to client
        current_app.logger.error(f"Gemini API test failed: {str(e)}", exc_info=True)
        return jsonify(
            {
                "success": False,
                "error": "API test failed. Check server logs for details.",
            }
        ), 500
