import hashlib
import logging
import os
import uuid

from app.extensions import cache, get_rate_limit, limiter
from app.middleware.security import sanitize_request_data
from app.models import FactCheck, Like, Post, Reel, User, db
from app.modules.search.service import AiSearchService
from app.utils.file_validation import (
    is_valid_image_file,
    validate_file_size,
    validate_url_path_length,
)
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import and_, or_
from sqlalchemy.orm import joinedload

logger = logging.getLogger(__name__)
users_bp = Blueprint("users", __name__)

USER_NOT_FOUND_ERROR = "User not found"

# NOTE: Cache invalidation is now handled by the centralized system
# See: app/services/cache_invalidation_service.py
# The old _invalidate_user_profile_cache() function has been removed
# All cache invalidations now use invalidate_cache() from the centralized service


def allowed_file(filename, allowed_extensions):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def get_pagination_params(max_per_page=100):
    """Get pagination parameters with limits."""
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(max(1, request.args.get("per_page", 12, type=int)), max_per_page)
    return page, per_page


# ===== CACHE KEY PREFIX FUNCTIONS =====
# These functions generate cache key prefixes for decorator-based caching
# They include user_id for personalized data (is_following, is_liked, etc.)


def make_user_profile_cache_key(username):
    """Generate cache key prefix for user profile endpoint including user_id for personalized data"""
    user_id = get_jwt_identity()
    if user_id:
        return f"user_profile:{username}:{user_id}"
    return f"user_profile:{username}:anonymous"


def make_user_posts_cache_key(username):
    """Generate cache key prefix for user posts endpoint including user_id for personalized data"""
    page, per_page = get_pagination_params()
    page_part = f":page={page}:per_page={per_page}"
    user_id = get_jwt_identity()
    if user_id:
        return f"user_posts:{username}:{user_id}{page_part}"
    return f"user_posts:{username}:anonymous{page_part}"


def make_user_reels_cache_key(username):
    """Generate cache key prefix for user reels endpoint including user_id for personalized data"""
    page, per_page = get_pagination_params()
    page_part = f":page={page}:per_page={per_page}"
    user_id = get_jwt_identity()
    if user_id:
        return f"user_reels:{username}:{user_id}{page_part}"
    return f"user_reels:{username}:anonymous{page_part}"


def _resolve_username(args, kwargs):
    """Helper to extract username from view arguments"""
    if "username" in kwargs and kwargs["username"]:
        return kwargs["username"]
    if args:
        return args[0]
    return request.view_args.get("username") if request.view_args else None


def user_posts_cache_key(*args, **kwargs):
    username = _resolve_username(args, kwargs) or "unknown"
    return make_user_posts_cache_key(username)


def user_reels_cache_key(*args, **kwargs):
    username = _resolve_username(args, kwargs) or "unknown"
    return make_user_reels_cache_key(username)


@users_bp.route("/<username>", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_USER_PROFILE"))
def get_user_profile(username):
    """
    Get user profile by username (OPTIMIZED MANUAL CACHE) - Requires authentication

    Purpose:
    1. Returns user profile data (username, full_name, bio, profile_picture, posts_count, etc.)
    2. Provides personalized data (is_following status) based on current logged-in user

    Caching Strategy:
    - Manual caching (decorator not suitable due to complex logic)
    - Cache key: user_profile:{username}:{user_id} (personalized per-user)
    - TTL: 300s (5 minutes)
    - Skip cache for own profile (posts_count needs to be always fresh)
    - Automatically invalidated when User/Post/Reel models change

    Special Features:
    - ETag generation including posts_count for accurate browser cache invalidation
    - Different Cache-Control headers for own vs other profiles
    - Browser cache disabled for own profile to ensure fresh posts_count

    Future: Anonymous Mode Support
    - When anonymous mode is implemented, this endpoint will:
      - Accept 'X-Anonymous-Mode: true' header from frontend
      - Return same data (for UI consistency)
      - Disable tracking (view history, analytics) when anonymous mode is ON
      - Still provide is_following status (needed for UI)
      - Use same cache key (personalized data required)
    """
    # Get current user ID for personalized data
    current_user_id = int(get_jwt_identity())

    # [FUTURE: Anonymous Mode] Check if user is browsing in anonymous mode
    # is_anonymous_mode = request.headers.get('X-Anonymous-Mode') == 'true'
    # When implemented: This will disable tracking while maintaining same data response

    # Cache key includes current user ID for personalized is_following status
    # [FUTURE: Anonymous Mode] Same cache key will be used (personalized data needed for UI)
    cache_key = f"user_profile:{username}:{current_user_id}"

    # Get user early to check if we should skip cache
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    # Skip cache for authenticated users viewing their own profile (posts_count needs to be fresh)
    is_own_profile = current_user_id == user.id

    # Try cache first (skip cache for users viewing their own profile)
    if not is_own_profile:
        cached_data = cache.get(cache_key)
        if cached_data:
            response = jsonify(cached_data)
            response.headers["X-Cache"] = "HIT"
            # Include ETag even for cached responses for browser validation
            etag_data = f"{user.id}:{user.updated_at.isoformat() if user.updated_at else ''}:{cached_data.get('user', {}).get('is_following', False)}:{cached_data.get('user', {}).get('posts_count', 0)}"
            etag = hashlib.sha256(etag_data.encode()).hexdigest()[:16]
            response.headers["ETag"] = f'"{etag}"'
            response.headers["Cache-Control"] = "public, max-age=300"
            return response, 200

    # Fetch user data with personalized is_following status
    user_data = user.to_dict()

    # Check if current user is following this user
    # [FUTURE: Anonymous Mode] This check will remain (needed for UI to show follow/unfollow button)
    if not is_own_profile:
        current_user = User.query.get(current_user_id)
        try:
            user_data["is_following"] = (
                current_user.is_following(user) if current_user else False
            )
        except Exception as e:
            logger.debug(f"Failed to check following status: {e}")
            user_data["is_following"] = False
    else:
        user_data["is_following"] = False

    response_data = {"user": user_data}

    # [FUTURE: Anonymous Mode] Tracking will be conditionally disabled here
    # if not is_anonymous_mode:
    #     track_profile_view(current_user_id, user.id)
    #     update_user_analytics(user.id, 'profile_view')

    # Cache the response (only for other users' profiles, not own profile)
    # [FUTURE: Anonymous Mode] Same caching strategy (personalized data required)
    if not is_own_profile:
        cache.set(cache_key, response_data, timeout=300)

    # Generate ETag including posts_count for accurate browser cache invalidation
    etag_data = f"{user.id}:{user.updated_at.isoformat() if user.updated_at else ''}:{user_data.get('is_following', False)}:{user_data.get('posts_count', 0)}"
    etag = hashlib.sha256(etag_data.encode()).hexdigest()[:16]

    response = jsonify(response_data)
    response.headers["ETag"] = f'"{etag}"'

    # Set Cache-Control headers based on profile ownership
    # [FUTURE: Anonymous Mode] Same browser cache strategy (data consistency)
    if is_own_profile:
        # Own profile - no browser cache to ensure fresh posts_count
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    else:
        # Other profiles - allow short cache with ETag validation
        response.headers["Cache-Control"] = "public, max-age=300"  # 5 minutes

    response.headers["X-Cache"] = "MISS"

    return response, 200


@users_bp.route("/profile", methods=["PUT"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_AUTH_PROFILE"))
def update_profile():
    """
    Update user profile (bio, full_name) - Rate limited

    Updates: full_name, bio
    Cache invalidation: Automatically invalidates auth:me cache and user profile cache
    """
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    data = sanitize_request_data(request.get_json() or {})

    # Update allowed fields with validation
    # Industry standards: full_name (50-100), bio (150-255)
    changed_fields = []
    field_rules = {
        "full_name": {
            "max_len": 100,
            "error": "Full name must be 100 characters or less",
        },
        "bio": {
            "max_len": 150,
            "error": "Bio must be 150 characters or less",
        },
    }

    for field, rules in field_rules.items():
        if field not in data:
            continue

        value = str(data[field]).strip()
        if len(value) > rules["max_len"]:
            return jsonify({"error": rules["error"]}), 400

        current_value = getattr(user, field) or ""
        if value != current_value:
            setattr(user, field, value)
            changed_fields.append(field)

    if not changed_fields:
        return (
            jsonify(
                {
                    "message": "No changes detected",
                    "user": user.to_dict(include_email=True),
                }
            ),
            200,
        )

    try:
        db.session.commit()

        # Centralized cache invalidation
        from app.services.cache_invalidation_service import invalidate_cache

        invalidate_cache(
            model="User",
            operation="update",
            instance=user,
            changed_fields=changed_fields,
        )

        return jsonify(
            {
                "message": "Profile updated successfully",
                "user": user.to_dict(include_email=True),
            }
        ), 200
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to update profile for user {user_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to update profile"}), 500


@users_bp.route("/<username>/posts", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_USER_POSTS"))
@cache.cached(timeout=60, key_prefix=user_posts_cache_key)
def get_user_posts(username):
    """
    Get all posts by a user (OPTIMIZED N+1 & CACHED) - Requires authentication

    Purpose:
    1. Returns paginated list of posts by a specific user
    2. Provides personalized data (is_liked status) based on current logged-in user
    3. Includes fact-check information for each post

    Caching Strategy:
    - Decorator-based caching with 60s TTL
    - Cache key includes username, user_id, page, per_page (personalized per-user)
    - Automatically invalidated when Post is created/deleted for this user

    Future: Anonymous Mode Support
    - When anonymous mode is implemented, this endpoint will:
      - Accept 'X-Anonymous-Mode: true' header from frontend
      - Return same data (for UI consistency)
      - Disable tracking (view history, analytics) when anonymous mode is ON
      - Still provide is_liked status (needed for UI)
      - Use same cache key (personalized data required)
    """
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    page, per_page = get_pagination_params(max_per_page=100)

    # [FUTURE: Anonymous Mode] Check if user is browsing in anonymous mode
    # is_anonymous_mode = request.headers.get('X-Anonymous-Mode') == 'true'
    # When implemented: This will disable tracking while maintaining same data response

    # Get current user for 'is_liked' check
    # [FUTURE: Anonymous Mode] Same user ID will be used (personalized data needed for UI)
    current_user_id = int(get_jwt_identity())

    # 1. Fetch posts with author eagerly loaded
    posts_pagination = (
        Post.query.options(joinedload(Post.author))
        .filter_by(user_id=user.id)
        .order_by(Post.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    posts_items = posts_pagination.items

    # 2. Batch Fetch FactChecks and Likes to avoid N+1
    fact_checks_map = {}
    liked_post_ids = set()

    if posts_items:
        post_ids = [p.id for p in posts_items]

        # Fetch FactChecks (1 query)
        # We fetch all fact checks and map the latest one to the post
        all_fact_checks = (
            FactCheck.query.filter(FactCheck.post_id.in_(post_ids))
            .order_by(FactCheck.created_at.asc())
            .all()
        )

        for fc in all_fact_checks:
            fact_checks_map[fc.post_id] = fc

        # Fetch Likes (1 query)
        # [FUTURE: Anonymous Mode] This check will remain (needed for UI to show like/unlike button)
        likes = Like.query.filter(
            Like.user_id == current_user_id, Like.post_id.in_(post_ids)
        ).all()
        liked_post_ids = {like.post_id for like in likes}

    # [FUTURE: Anonymous Mode] Tracking will be conditionally disabled here
    # if not is_anonymous_mode:
    #     track_user_posts_view(current_user_id, user.id)

    # 3. Construct response
    posts = []
    for post in posts_items:
        posts.append(
            post.to_dict(
                current_user_id=current_user_id,
                is_liked=(post.id in liked_post_ids),
                fact_check=fact_checks_map.get(post.id),
            )
        )

    return jsonify(
        {
            "posts": posts,
            "total": posts_pagination.total,
            "pages": posts_pagination.pages,
            "current_page": page,
        }
    ), 200


@users_bp.route("/<username>/reels", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_USER_REELS"))
@cache.cached(timeout=60, key_prefix=user_reels_cache_key)
def get_user_reels(username):
    """
    Get all reels by a user (OPTIMIZED N+1 & CACHED) - Requires authentication

    Purpose:
    1. Returns paginated list of reels by a specific user
    2. Provides personalized data (is_liked status) based on current logged-in user
    3. Includes fact-check information for each reel

    Caching Strategy:
    - Decorator-based caching with 60s TTL
    - Cache key includes username, user_id, page, per_page (personalized per-user)
    - Automatically invalidated when Reel is created/deleted for this user

    Future: Anonymous Mode Support
    - When anonymous mode is implemented, this endpoint will:
      - Accept 'X-Anonymous-Mode: true' header from frontend
      - Return same data (for UI consistency)
      - Disable tracking (view history, analytics) when anonymous mode is ON
      - Still provide is_liked status (needed for UI)
      - Use same cache key (personalized data required)
    """
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    page, per_page = get_pagination_params(max_per_page=100)

    # [FUTURE: Anonymous Mode] Check if user is browsing in anonymous mode
    # is_anonymous_mode = request.headers.get('X-Anonymous-Mode') == 'true'
    # When implemented: This will disable tracking while maintaining same data response

    # Get current user for 'is_liked' check
    # [FUTURE: Anonymous Mode] Same user ID will be used (personalized data needed for UI)
    current_user_id = int(get_jwt_identity())

    # 1. Fetch reels with author eagerly loaded
    reels_pagination = (
        Reel.query.options(joinedload(Reel.author))
        .filter_by(user_id=user.id)
        .order_by(Reel.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    reels_items = reels_pagination.items

    # 2. Batch Fetch FactChecks and Likes
    fact_checks_map = {}
    liked_reel_ids = set()

    if reels_items:
        reel_ids = [r.id for r in reels_items]

        # Fetch FactChecks (1 query)
        all_fact_checks = (
            FactCheck.query.filter(FactCheck.reel_id.in_(reel_ids))
            .order_by(FactCheck.created_at.asc())
            .all()
        )

        for fc in all_fact_checks:
            fact_checks_map[fc.reel_id] = fc

        # Fetch Likes (1 query)
        # [FUTURE: Anonymous Mode] This check will remain (needed for UI to show like/unlike button)
        likes = Like.query.filter(
            Like.user_id == current_user_id, Like.reel_id.in_(reel_ids)
        ).all()
        liked_reel_ids = {like.reel_id for like in likes}

    # [FUTURE: Anonymous Mode] Tracking will be conditionally disabled here
    # if not is_anonymous_mode:
    #     track_user_reels_view(current_user_id, user.id)

    # 3. Construct response
    reels = []
    for reel in reels_items:
        reels.append(
            reel.to_dict(
                current_user_id=current_user_id,
                is_liked=(reel.id in liked_reel_ids),
                fact_check=fact_checks_map.get(reel.id),
            )
        )

    return jsonify(
        {
            "reels": reels,
            "total": reels_pagination.total,
            "pages": reels_pagination.pages,
            "current_page": page,
        }
    ), 200


# User Search Endpoint - Used by Explore page for user discovery
@users_bp.route("/search", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_USER_PROFILE"))
def search_users():
    """Search users by username or full name - Requires authentication"""
    query = request.args.get("q", "", type=str).strip()

    if not query:
        return jsonify({"users": []}), 200

    # Sanitize input: limit length to 100 chars
    query = query[:100]

    # PREVENT DoS: Remove wildcards to stop '%%%' queries from hanging the DB
    query = query.replace("%", "").replace("_", "")

    if not query:
        return jsonify({"users": []}), 200

    # Prepare the search pattern separately (Cleaner for SAST tools)
    search_pattern = f"%{query}%"

    # Get current user to exclude from results and check following status
    current_user_id = int(get_jwt_identity())

    users = (
        User.query.filter(
            and_(
                User.id != current_user_id,  # Exclude current user from results
                or_(
                    User.username.ilike(search_pattern),
                    User.full_name.ilike(search_pattern),
                ),
            )
        )
        .limit(20)
        .all()
    )

    # Add is_following status for each user
    current_user = User.query.get(current_user_id)
    users_data = []
    for user in users:
        user_dict = user.to_dict()
        try:
            user_dict["is_following"] = (
                current_user.is_following(user) if current_user else False
            )
        except Exception:
            user_dict["is_following"] = False
        users_data.append(user_dict)

    return jsonify({"users": users_data}), 200


@users_bp.route("/<username>/ai-search", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_AI_SEARCH"))
def ai_search_posts(username):
    """
    Optimized AI-powered semantic search for user's posts and reels.
    (OPTIMIZED RESULT FETCHING + CACHED)

    Purpose:
    1. AI-powered semantic search through user's posts and reels
    2. Uses Gemini AI for intelligent content matching
    3. Returns relevant results based on query meaning (not just keywords)

    Future: Anonymous Mode Support
    - When anonymous mode is implemented, this endpoint will:
      - Accept 'X-Anonymous-Mode: true' header from frontend
      - Return same search results (for UI consistency)
      - Disable tracking (search history, analytics) when anonymous mode is ON
      - Use same cache key (search results are user-specific, not viewer-specific)
    """
    # Use cache imported from app module
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    data = sanitize_request_data(request.get_json() or {})
    query = data.get("query", "").strip()

    if not query:
        return jsonify({"error": "Search query is required"}), 400

    # [FUTURE: Anonymous Mode] Check if user is browsing in anonymous mode
    # is_anonymous_mode = request.headers.get('X-Anonymous-Mode') == 'true'
    # When implemented: This will disable tracking while maintaining same search results

    cache_key = AiSearchService.build_cache_key(username, query)

    try:
        service = AiSearchService(
            user=user,
            query=query,
            cache=cache,
            cache_key=cache_key,
            gemini_api_key=current_app.config.get("GEMINI_API_KEY"),
        )
        response_data, cache_hit = service.run()
        response = jsonify(response_data)
        response.headers["X-Cache"] = "HIT" if cache_hit else "MISS"
        return response, 200

    except Exception as e:
        logger.error(f"AI Search Error: {str(e)}", exc_info=True)
        return jsonify({"error": "Search failed. Please try again"}), 500


@users_bp.route("/profile-picture", methods=["POST"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_PROFILE_PICTURE"))
def upload_profile_picture():
    """Upload or update user profile picture"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    if "profile_picture" not in request.files:
        return jsonify({"error": "No image file provided"}), 400

    file = request.files["profile_picture"]

    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    if not allowed_file(file.filename, current_app.config["ALLOWED_IMAGE_EXTENSIONS"]):
        return jsonify({"error": "Invalid file type. Only images are allowed"}), 400

    # SECURITY: Validate actual file content (magic bytes) to prevent malicious files
    if not is_valid_image_file(file):
        return jsonify(
            {"error": "Invalid image file. File content does not match image format"}
        ), 400

    # Use config as single source of truth
    max_image_mb = current_app.config["MAX_IMAGE_UPLOAD_MB"]
    is_valid_size, _ = validate_file_size(file, max_image_mb)
    if not is_valid_size:
        return jsonify({"error": f"File size exceeds {max_image_mb}MB limit"}), 400

    try:
        # Delete old profile picture with path validation
        if user.profile_picture:
            # SECURITY: Use realpath to resolve symbolic links and prevent path traversal
            old_filepath = os.path.realpath(
                os.path.join(current_app.root_path, user.profile_picture.lstrip("/"))
            )
            upload_base = os.path.realpath(
                os.path.join(current_app.root_path, "static", "uploads")
            )
            # Validate path is within upload directory using startswith (more secure than commonpath)
            if old_filepath.startswith(upload_base) and os.path.exists(old_filepath):
                os.remove(old_filepath)

        file_ext = file.filename.rsplit(".", 1)[1].lower()
        filename = f"profile_{uuid.uuid4().hex}.{file_ext}"
        filepath = os.path.join(
            current_app.config["UPLOAD_FOLDER"], "profiles", filename
        )

        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        file.save(filepath)

        # Generate the URL path that will be stored in database
        profile_picture_url = f"/static/uploads/profiles/{filename}"

        # SECURITY: Validate URL path length against database String(255) constraint
        is_valid_url_length, url_length = validate_url_path_length(profile_picture_url)
        if not is_valid_url_length:
            # Cleanup the saved file
            if os.path.exists(filepath):
                os.remove(filepath)
            return jsonify(
                {
                    "error": f"Generated file path too long ({url_length} chars). Maximum 255 characters allowed."
                }
            ), 400

        user.profile_picture = profile_picture_url
        db.session.commit()

        # Centralized cache invalidation
        from app.services.cache_invalidation_service import invalidate_cache

        invalidate_cache(
            model="User",
            operation="update",
            instance=user,
            changed_fields=["profile_picture"],
        )

        return jsonify(
            {
                "message": "Profile picture updated successfully",
                "profile_picture": user.profile_picture,
                "user": user.to_dict(),
            }
        ), 200

    except Exception:
        db.session.rollback()
        return jsonify({"error": "Failed to update profile picture"}), 500


@users_bp.route("/profile-picture", methods=["DELETE"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_PROFILE_PICTURE"))
def delete_profile_picture():
    """Delete user profile picture"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)

    if not user:
        return jsonify({"error": USER_NOT_FOUND_ERROR}), 404

    if not user.profile_picture:
        return jsonify({"message": "No profile picture to delete"}), 200

    try:
        # SECURITY: Use realpath to resolve symbolic links and prevent path traversal
        filepath = os.path.realpath(
            os.path.join(current_app.root_path, user.profile_picture.lstrip("/"))
        )
        upload_base = os.path.realpath(
            os.path.join(current_app.root_path, "static", "uploads")
        )
        # Validate path is within upload directory using startswith (more secure than commonpath)
        if filepath.startswith(upload_base) and os.path.exists(filepath):
            os.remove(filepath)

        user.profile_picture = None
        db.session.commit()

        # Centralized cache invalidation
        from app.services.cache_invalidation_service import invalidate_cache

        invalidate_cache(
            model="User",
            operation="update",
            instance=user,
            changed_fields=["profile_picture"],
        )

        return jsonify(
            {"message": "Profile picture deleted successfully", "user": user.to_dict()}
        ), 200

    except Exception:
        db.session.rollback()
        return jsonify({"error": "Failed to delete profile picture"}), 500
