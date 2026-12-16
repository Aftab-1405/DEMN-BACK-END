"""
Centralized Cache Invalidation Service

This service provides a smart, generic way to manage cache invalidation
based on database changes. It automatically determines which caches should
be invalidated when data changes.

Usage:
    from app.services.cache_invalidation_service import invalidate_cache

    # When a post is deleted
    invalidate_cache(model='Post', operation='delete', instance=post)

    # When user profile is updated
    invalidate_cache(model='User', operation='update', instance=user,
                     changed_fields=['full_name', 'bio'])

    # When a like is created
    invalidate_cache(model='Like', operation='create', instance=like)
"""

import logging
from typing import Any

from app.extensions import cache
from flask import current_app

logger = logging.getLogger(__name__)


# =============================================================================
# Pattern Generator Functions (extracted to reduce cognitive complexity)
# =============================================================================


def _get_user_from_instance(instance):
    """Helper to get User from various instance types."""
    from app.models import Post, Reel, User

    if hasattr(instance, "post_id") and instance.post_id:
        post = Post.query.get(instance.post_id)
        if post and post.author:
            return post.author
    if hasattr(instance, "reel_id") and instance.reel_id:
        reel = Reel.query.get(instance.reel_id)
        if reel and reel.author:
            return reel.author
    if hasattr(instance, "author") and instance.author:
        return instance.author
    if hasattr(instance, "username"):
        return instance
    if hasattr(instance, "user_id"):
        return User.query.get(instance.user_id)
    return None


def _get_username_from_instance(instance) -> str | None:
    """Helper to get username from various instance types."""
    user = _get_user_from_instance(instance)
    return user.username if user and hasattr(user, "username") else None


def _safe_pattern_call(func):
    """Decorator to wrap pattern functions with exception handling."""

    def wrapper(instance):
        try:
            return func(instance)
        except Exception as e:
            logger.warning(f"Cache pattern error in {func.__name__}: {e}")
            return []

    return wrapper


@_safe_pattern_call
def _user_profile_pattern(instance) -> list[str]:
    """Generate user profile cache pattern for a specific user."""
    username = _get_username_from_instance(instance)
    return [f"user_profile:{username}:*"] if username else []


@_safe_pattern_call
def _user_posts_pattern(instance) -> list[str]:
    """Generate user posts cache pattern for a specific user."""
    username = None
    if hasattr(instance, "post_id") and instance.post_id:
        from app.models import Post

        post = Post.query.get(instance.post_id)
        if post and post.author:
            username = post.author.username
    elif hasattr(instance, "reel_id") and instance.reel_id:
        # Not a post-related change
        username = None
    else:
        username = _get_username_from_instance(instance)
    return [f"user_posts:{username}:*"] if username else []


@_safe_pattern_call
def _user_reels_pattern(instance) -> list[str]:
    """Generate user reels cache pattern for a specific user."""
    username = None
    if hasattr(instance, "reel_id") and instance.reel_id:
        from app.models import Reel

        reel = Reel.query.get(instance.reel_id)
        if reel and reel.author:
            username = reel.author.username
    elif hasattr(instance, "post_id") and instance.post_id:
        # Not a reel-related change
        username = None
    else:
        username = _get_username_from_instance(instance)
    return [f"user_reels:{username}:*"] if username else []


@_safe_pattern_call
def _ai_search_pattern(instance) -> list[str]:
    """Generate AI search cache pattern for a specific user."""
    username = _get_username_from_instance(instance)
    return [f"ai_search:{username}:*"] if username else []


@_safe_pattern_call
def _posts_feed_pattern(instance) -> list[str]:
    """Generate posts feed cache pattern - invalidate all users' feed caches."""
    return ["posts_feed:*"]


@_safe_pattern_call
def _reels_feed_pattern(instance) -> list[str]:
    """Generate reels feed cache pattern - invalidate all users' feed caches."""
    return ["reels_feed:*"]


@_safe_pattern_call
def _social_feed_pattern(instance) -> list[str]:
    """Generate social feed cache pattern - invalidate all users' feed caches."""
    return ["social_feed:*"]


@_safe_pattern_call
def _social_feed_user_pattern(instance) -> list[str]:
    """Generate social feed cache pattern for a specific user."""
    if hasattr(instance, "id"):
        return [f"social_feed:{instance.id}:*"]
    return []


@_safe_pattern_call
def _social_explore_pattern(instance) -> list[str]:
    """Generate social explore cache pattern - invalidate all users' explore caches."""
    return ["social_explore:*"]


@_safe_pattern_call
def _single_post_pattern(instance) -> list[str]:
    """Generate single post cache pattern - invalidate all users' caches for posts."""
    post_id = getattr(instance, "post_id", None) or getattr(instance, "id", None)
    return ["post:user:*"] if post_id else []


@_safe_pattern_call
def _single_reel_pattern(instance) -> list[str]:
    """Generate single reel cache pattern - invalidate all users' caches for reels."""
    reel_id = getattr(instance, "reel_id", None) or getattr(instance, "id", None)
    return ["reel:user:*"] if reel_id else []


@_safe_pattern_call
def _post_comments_pattern(instance) -> list[str]:
    """Generate post comments cache pattern."""
    if hasattr(instance, "post_id") and instance.post_id:
        return ["post_comments:user:*"]
    return []


@_safe_pattern_call
def _reel_comments_pattern(instance) -> list[str]:
    """Generate reel comments cache pattern."""
    if hasattr(instance, "reel_id") and instance.reel_id:
        return ["reel_comments:user:*"]
    return []


@_safe_pattern_call
def _fact_check_status_post_pattern(instance) -> list[str]:
    """Generate fact-check status cache pattern for posts."""
    post_id = None
    if hasattr(instance, "post_id"):
        post_id = instance.post_id
    elif hasattr(instance, "id") and hasattr(instance, "verification_status"):
        post_id = instance.id
    return [f"fact_check_status:post:{post_id}"] if post_id else []


@_safe_pattern_call
def _fact_check_status_reel_pattern(instance) -> list[str]:
    """Generate fact-check status cache pattern for reels."""
    reel_id = None
    if hasattr(instance, "reel_id"):
        reel_id = instance.reel_id
    elif hasattr(instance, "id") and hasattr(instance, "verification_status"):
        reel_id = instance.id
    return [f"fact_check_status:reel:{reel_id}"] if reel_id else []


@_safe_pattern_call
def _fact_check_reports_pattern(instance) -> list[str]:
    """Generate fact-check reports cache pattern."""
    return ["/api/fact-check/my-reports*"]


@_safe_pattern_call
def _fact_check_reports_user_pattern(instance) -> list[str]:
    """Generate fact-check reports cache pattern for post/reel author."""
    if hasattr(instance, "user_id"):
        return [f"fact_check_reports:{instance.user_id}:*"]
    return []


@_safe_pattern_call
def _user_analytics_pattern(instance) -> list[str]:
    """Generate user analytics cache pattern for content author."""
    from app.models import Post, Reel

    user_id = None
    if hasattr(instance, "user_id"):
        user_id = instance.user_id
    elif hasattr(instance, "post_id"):
        post = Post.query.get(instance.post_id)
        user_id = post.user_id if post else None
    elif hasattr(instance, "reel_id"):
        reel = Reel.query.get(instance.reel_id)
        user_id = reel.user_id if reel else None
    elif hasattr(instance, "id") and hasattr(instance, "followers_count"):
        user_id = instance.id

    return [f"/api/analytics/user/{user_id}*"] if user_id else []


@_safe_pattern_call
def _user_growth_analytics_pattern(instance) -> list[str]:
    """Generate user growth analytics cache pattern for content author."""
    if hasattr(instance, "user_id"):
        return [f"/api/analytics/user/{instance.user_id}/growth*"]
    return []


@_safe_pattern_call
def _social_followers_pattern(instance) -> list[str]:
    """Generate social followers cache pattern."""
    if hasattr(instance, "username"):
        return [f"social_followers:{instance.username}:*"]
    return []


@_safe_pattern_call
def _social_following_pattern(instance) -> list[str]:
    """Generate social following cache pattern."""
    if hasattr(instance, "username"):
        return [f"social_following:{instance.username}:*"]
    return []


@_safe_pattern_call
def _comment_suggestions_pattern(instance) -> list[str]:
    """Generate comment suggestions cache pattern."""
    if hasattr(instance, "id"):
        return ["comment_suggestions:*", "reel_comment_suggestions:*"]
    return []


@_safe_pattern_call
def _auth_me_pattern(instance) -> list[str]:
    """Generate auth:me cache pattern for a specific user."""
    if hasattr(instance, "id"):
        return [f"auth:me:{instance.id}*"]
    return []


@_safe_pattern_call
def _follow_pattern(instance) -> list[str]:
    """Generate patterns for both follower and followed users."""
    from app.models import User

    patterns = []
    if hasattr(instance, "follower_id"):
        follower = User.query.get(instance.follower_id)
        if follower:
            patterns.append(f"user_profile:{follower.username}:*")
        if hasattr(instance, "followed_id"):
            followed = User.query.get(instance.followed_id)
            if followed:
                patterns.append(f"user_profile:{followed.username}:*")
    return patterns


# =============================================================================
# Cache Registry Class
# =============================================================================


class CacheRegistry:
    """
    Registry that maps database models/tables to cache key patterns.

    This allows the system to automatically determine which caches
    should be invalidated when data changes.
    """

    def __init__(self):
        self._registry: dict[str, list[Any]] = {}
        self._field_dependencies: dict[str, dict[str, list[Any]]] = {}
        self._initialize_registry()

    def _initialize_registry(self):
        """Initialize the cache registry with all known dependencies."""
        self._register_analytics_patterns()
        self._register_user_patterns()
        self._register_post_patterns()
        self._register_reel_patterns()
        self._register_feed_patterns()
        self._register_social_patterns()
        self._register_fact_check_patterns()
        self._register_comment_patterns()

    def _register_analytics_patterns(self):
        """Register analytics-related cache patterns."""
        analytics_patterns = [
            "/api/analytics/platform*",
            "/api/analytics/trending*",
            "/api/analytics/fact-check-stats*",
        ]
        for model in ["Post", "Reel", "Like", "Comment", "FactCheck"]:
            self.register(model, analytics_patterns)
        self.register_field("User", "followers_count", analytics_patterns)
        self.register_field("User", "following_count", analytics_patterns)

    def _register_user_patterns(self):
        """Register user-related cache patterns."""
        self.register("User", [_user_profile_pattern, _auth_me_pattern])
        self.register("Post", [_user_profile_pattern, _user_posts_pattern])
        self.register("Reel", [_user_profile_pattern, _user_reels_pattern])
        for model in ["Like", "Comment", "FactCheck"]:
            self.register(model, [_user_posts_pattern, _user_reels_pattern])

        # User analytics patterns
        for model in ["Post", "Reel", "Like", "Comment"]:
            self.register(model, [_user_analytics_pattern])
        self.register("Post", [_user_growth_analytics_pattern])
        self.register("Reel", [_user_growth_analytics_pattern])

        self.register_field("Post", "verification_status", [_user_analytics_pattern])
        self.register_field("Reel", "verification_status", [_user_analytics_pattern])
        self.register_field("User", "followers_count", [_user_analytics_pattern])

    def _register_post_patterns(self):
        """Register post-related cache patterns."""
        self.register("Post", [_ai_search_pattern, _single_post_pattern])
        self.register("Like", [_single_post_pattern])
        self.register("Comment", [_single_post_pattern])
        self.register_field("Post", "verification_status", [_single_post_pattern])
        self.register_field("Post", "caption", [_comment_suggestions_pattern])

    def _register_reel_patterns(self):
        """Register reel-related cache patterns."""
        self.register("Reel", [_ai_search_pattern, _single_reel_pattern])
        self.register("Like", [_single_reel_pattern])
        self.register("Comment", [_single_reel_pattern])

    def _register_feed_patterns(self):
        """Register feed-related cache patterns."""
        # Posts feed
        self.register("Post", [_posts_feed_pattern])
        self.register("Like", [_posts_feed_pattern])
        self.register("Comment", [_posts_feed_pattern])
        self.register_field("Post", "verification_status", [_posts_feed_pattern])

        # Reels feed
        self.register("Reel", [_reels_feed_pattern])
        self.register("Comment", [_reels_feed_pattern])
        self.register_field("Reel", "verification_status", [_reels_feed_pattern])

    def _register_social_patterns(self):
        """Register social-related cache patterns."""
        # Social feed
        for model in ["Post", "Reel", "Like", "Comment"]:
            self.register(model, [_social_feed_pattern])
        self.register_field("Post", "verification_status", [_social_feed_pattern])
        self.register_field("Reel", "verification_status", [_social_feed_pattern])
        self.register_field("User", "following_count", [_social_feed_user_pattern])

        # Social explore
        for model in ["Post", "Reel", "Like", "Comment"]:
            self.register(model, [_social_explore_pattern])
        self.register_field("Post", "verification_status", [_social_explore_pattern])
        self.register_field("Reel", "verification_status", [_social_explore_pattern])

        # Social followers/following
        self.register_field("User", "followers_count", [_social_followers_pattern])
        self.register_field("User", "following_count", [_social_following_pattern])

    def _register_fact_check_patterns(self):
        """Register fact-check-related cache patterns."""
        self.register(
            "FactCheck",
            [
                _fact_check_status_post_pattern,
                _fact_check_status_reel_pattern,
                _fact_check_reports_pattern,
            ],
        )
        self.register_field(
            "Post",
            "verification_status",
            [
                _fact_check_status_post_pattern,
                _fact_check_reports_user_pattern,
            ],
        )
        self.register_field(
            "Reel",
            "verification_status",
            [
                _fact_check_status_reel_pattern,
                _fact_check_reports_user_pattern,
            ],
        )

    def _register_comment_patterns(self):
        """Register comment-related cache patterns."""
        self.register("Comment", [_post_comments_pattern, _reel_comments_pattern])

    def register(self, model_name: str, patterns: list[Any]):
        """Register cache patterns for a model."""
        if model_name not in self._registry:
            self._registry[model_name] = []
        self._registry[model_name].extend(patterns)

    def register_field(self, model_name: str, field_name: str, patterns: list[Any]):
        """Register cache patterns for specific field changes."""
        if model_name not in self._field_dependencies:
            self._field_dependencies[model_name] = {}
        if field_name not in self._field_dependencies[model_name]:
            self._field_dependencies[model_name][field_name] = []
        self._field_dependencies[model_name][field_name].extend(patterns)

    def get_patterns(
        self,
        model_name: str,
        instance: Any = None,
        changed_fields: list[str] = None,
        **kwargs,  # Accept additional kwargs for forward compatibility
    ) -> set[str]:
        """Get all cache patterns that should be invalidated."""
        patterns = set()
        patterns.update(self._get_model_patterns(model_name, instance))
        patterns.update(self._get_field_patterns(model_name, instance, changed_fields))
        return patterns

    def _get_model_patterns(self, model_name: str, instance: Any) -> set[str]:
        """Get patterns from model-level registrations."""
        patterns = set()
        if model_name not in self._registry:
            return patterns

        for pattern in self._registry[model_name]:
            self._add_pattern_result(patterns, pattern, instance)
        return patterns

    def _get_field_patterns(
        self, model_name: str, instance: Any, changed_fields: list[str] | None
    ) -> set[str]:
        """Get patterns from field-level registrations."""
        patterns = set()
        if not changed_fields or model_name not in self._field_dependencies:
            return patterns

        for field in changed_fields:
            if field in self._field_dependencies[model_name]:
                for pattern in self._field_dependencies[model_name][field]:
                    self._add_pattern_result(patterns, pattern, instance)
        return patterns

    def _add_pattern_result(self, patterns: set[str], pattern: Any, instance: Any):
        """Add pattern result to the patterns set."""
        if callable(pattern):
            try:
                result = pattern(instance)
                if isinstance(result, list):
                    patterns.update(result)
                elif result:
                    patterns.add(result)
            except Exception as e:
                logger.warning(f"Cache pattern error: {e}")
        elif isinstance(pattern, str):
            patterns.add(pattern)
        elif isinstance(pattern, dict) and "pattern" in pattern:
            patterns.add(pattern["pattern"])


# Global registry instance
_cache_registry = CacheRegistry()


def _get_redis_client():
    """Extract Redis client from cache backend."""
    cache_backend = cache.cache
    for attr in ("_write_client", "_read_client", "client", "_redis"):
        if hasattr(cache_backend, attr):
            return getattr(cache_backend, attr)
    return None


def _collect_patterns(
    model: str,
    operation: str,
    instance: Any,
    changed_fields: list[str] | None,
    additional_patterns: list[str] | None,
) -> set[str]:
    """Collect all cache patterns to invalidate."""
    patterns = _cache_registry.get_patterns(
        model_name=model,
        operation=operation,
        instance=instance,
        changed_fields=changed_fields,
    )
    if additional_patterns:
        patterns.update(additional_patterns)
    return patterns


def _invalidate_all_patterns(
    redis_client, patterns: set[str], key_prefix: str, model: str, operation: str
) -> int:
    """Invalidate all patterns and return total deleted count."""
    total_deleted = 0
    for pattern in patterns:
        full_pattern = (
            pattern if pattern.startswith(key_prefix) else f"{key_prefix}{pattern}"
        )
        deleted = _invalidate_pattern(redis_client, full_pattern)
        total_deleted += deleted
        if deleted > 0:
            logger.info(
                f"[CACHE] Invalidated {deleted} keys matching '{full_pattern}' for {model}.{operation}"
            )
    return total_deleted


def invalidate_cache(
    model: str,
    operation: str,
    instance: Any = None,
    changed_fields: list[str] = None,
    additional_patterns: list[str] = None,
):
    """
    Centralized cache invalidation function.

    Automatically determines which caches to invalidate based on the model
    and operation type.
    """
    logger.info(
        f"[CACHE] >>> invalidate_cache called: model={model}, operation={operation}, instance={'present' if instance else 'None'}"
    )

    try:
        patterns = _collect_patterns(
            model, operation, instance, changed_fields, additional_patterns
        )
        logger.info(f"[CACHE] Patterns found for {model}.{operation}: {list(patterns)}")

        if not patterns:
            logger.debug(f"No cache patterns found for {model}.{operation}")
            return

        redis_client = _get_redis_client()
        if not redis_client:
            logger.warning(
                "Redis client not accessible, using delete_memoized fallback"
            )
            _fallback_invalidation(patterns)
            return

        key_prefix = current_app.config.get("CACHE_KEY_PREFIX", "india_")
        total_deleted = _invalidate_all_patterns(
            redis_client, patterns, key_prefix, model, operation
        )

        if total_deleted > 0:
            logger.info(
                f"[CACHE] Total: Invalidated {total_deleted} cache keys for {model}.{operation}"
            )
        else:
            logger.debug(
                f"[CACHE] No cache keys found to invalidate for {model}.{operation} (patterns: {list(patterns)})"
            )

    except Exception as exc:
        logger.warning(
            f"Failed to invalidate cache for {model}.{operation}: {exc}", exc_info=True
        )


def _scan_matching_keys(redis_client, pattern: str) -> list[str]:
    """Scan Redis for keys matching the pattern."""
    cursor = 0
    keys_found = []
    while True:
        cursor, keys = redis_client.scan(cursor, match=pattern, count=100)
        if keys:
            # Keys are always strings (decode_responses=True in CACHE_OPTIONS)
            keys_found.extend(keys)
        if cursor == 0:
            break
    return keys_found


def _delete_keys(redis_client, keys: list[str]) -> int:
    """Delete keys from Redis and return count deleted."""
    if not keys:
        return 0
    # Keys are always strings (decode_responses=True in CACHE_OPTIONS)
    if len(keys) == 1:
        redis_client.delete(keys[0])
    else:
        redis_client.delete(*keys)
    return len(keys)


def _invalidate_pattern(redis_client, pattern: str) -> int:
    """Invalidate all cache keys matching a pattern."""
    try:
        keys_found = _scan_matching_keys(redis_client, pattern)
        deleted = _delete_keys(redis_client, keys_found)
        if deleted > 0:
            logger.debug(f"Cleared {deleted} keys matching pattern: {pattern}")
        return deleted
    except Exception as exc:
        logger.warning(f"Failed to invalidate pattern {pattern}: {exc}")
        return 0


def _fallback_invalidation(patterns: set[str]):
    """
    Fallback method using delete_memoized when Redis is not accessible.
    This is less reliable but better than nothing.
    """
    try:
        from flask import current_app

        # Resolve registered endpoints without importing HTTP handlers into infrastructure.
        analytics_functions = {
            "analytics:platform*": current_app.view_functions["analytics.get_platform_analytics"],
            "analytics:trending*": current_app.view_functions["analytics.get_trending_content"],
            "analytics:fact_check*": current_app.view_functions["analytics.get_fact_check_stats"],
        }

        for pattern in patterns:
            # Try to match pattern to function
            for key, fn in analytics_functions.items():
                if pattern.startswith(key.replace("*", "")):
                    try:
                        cache.delete_memoized(fn)
                        logger.debug(
                            f"Cleared cache for {fn.__name__} via delete_memoized"
                        )
                    except Exception as exc:
                        logger.warning(
                            f"Failed to clear cache for {fn.__name__}: {exc}"
                        )

    except Exception as exc:
        logger.warning(f"Fallback invalidation failed: {exc}")


# Convenience functions for common operations
def invalidate_on_post_change(post, operation="update"):
    """Convenience function for post changes"""
    invalidate_cache(model="Post", operation=operation, instance=post)


def invalidate_on_reel_change(reel, operation="update"):
    """Convenience function for reel changes"""
    invalidate_cache(model="Reel", operation=operation, instance=reel)


def invalidate_on_user_change(user, operation="update", changed_fields=None):
    """Convenience function for user changes"""
    invalidate_cache(
        model="User", operation=operation, instance=user, changed_fields=changed_fields
    )


def invalidate_on_like_change(like, operation="create"):
    """Convenience function for like changes"""
    invalidate_cache(model="Like", operation=operation, instance=like)


def invalidate_on_comment_change(comment, operation="create"):
    """Convenience function for comment changes"""
    invalidate_cache(model="Comment", operation=operation, instance=comment)


def invalidate_on_fact_check_change(fact_check, operation="update"):
    """Convenience function for fact-check changes"""
    invalidate_cache(model="FactCheck", operation=operation, instance=fact_check)
