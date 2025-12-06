# Complete Endpoint Audit - Security, Rate Limiting & Caching

## Overview
This document provides a comprehensive audit of all API endpoints, including security status, rate limiting configuration, and caching implementation.

---

## 🔐 Rate Limiting Architecture

### Single Source of Truth: `config.py`
**Location:** `config.py` (lines 100-134)

All rate limits are defined in `config.py` as the **single source of truth** (base Config class, overridden in DevelopmentConfig):

**Base Config (Production defaults):**
- `RATELIMIT_DEFAULT = '100 per hour'`
- `RATELIMIT_REGISTRATION = '5 per hour'`
- `RATELIMIT_LOGIN = '10 per minute'`
- `RATELIMIT_AUTH_ME = '60 per minute'` - Get current user - frequently accessed
- `RATELIMIT_AUTH_PROFILE = '30 per hour'` - Update profile - less frequent
- `RATELIMIT_AUTH_PASSWORD_REQUIREMENTS = '120 per hour'` - Password requirements - static data, moderate limit
- `RATELIMIT_POST_CREATION = '20 per hour'`
- `RATELIMIT_POST_DELETION = '15 per hour'` - More restrictive than creation since it's destructive
- `RATELIMIT_COMMENT_CREATION = '60 per hour'` - Comments are lighter weight, allow more frequent creation
- `RATELIMIT_COMMENT_DELETION = '50 per hour'` - Comment deletion - slightly more restrictive than creation since it's destructive
- `RATELIMIT_COMMENT_LOOKUP = '120 per hour'` - Get comments - frequently accessed endpoint
- `RATELIMIT_COMMENT_SUGGESTIONS = '60 per hour'` - Comment suggestions - uses AI API, moderate limit to control costs
- `RATELIMIT_LIKE_ACTIONS = '120 per hour'` - Like/unlike actions - allow frequent interactions while preventing spam
- `RATELIMIT_REEL_CREATION = '20 per hour'`
- `RATELIMIT_REEL_DELETION = '15 per hour'` - Reel deletion - more restrictive than creation since it's destructive
- `RATELIMIT_REELS_FEED = '120 per hour'` - Get reels feed - frequently accessed endpoint
- `RATELIMIT_REEL_LOOKUP = '200 per hour'` - Get single reel - frequently accessed endpoint
- `RATELIMIT_FACT_CHECK = '30 per hour'`
- `RATELIMIT_NOTIFICATIONS = '120 per hour'`
- `RATELIMIT_NOTIFICATION_MUTATIONS = '60 per hour'`
- `RATELIMIT_NOTIFICATION_STREAM = '10 per minute'`
- `RATELIMIT_ANALYTICS = '30 per minute'`
- `RATELIMIT_PRE_PROCESS = '30 per hour'`
- `RATELIMIT_STATUS_CHECK = '60 per hour'`
- `RATELIMIT_PROFILE_PICTURE = '10 per hour'`
- `RATELIMIT_USER_PROFILE = '120 per hour'` - Get user profile - frequently accessed endpoint
- `RATELIMIT_USER_POSTS = '120 per hour'` - Get user posts - frequently accessed endpoint
- `RATELIMIT_USER_REELS = '120 per hour'` - Get user reels - frequently accessed endpoint
- `RATELIMIT_POSTS_FEED = '120 per hour'` - Get posts feed - frequently accessed endpoint
- `RATELIMIT_POST_LOOKUP = '200 per hour'` - Get single post - frequently accessed endpoint
- `RATELIMIT_SOCIAL_ACTIONS = '60 per hour'`
- `RATELIMIT_SOCIAL_FEED = '120 per hour'`
- `RATELIMIT_SOCIAL_LOOKUPS = '200 per hour'`
- `RATELIMIT_AI_SEARCH = '20 per hour'`

**Development Config Overrides (lines 141-168):**
The following rate limits are overridden in `DevelopmentConfig` with higher values for testing. Rate limits not listed below (such as `RATELIMIT_POST_DELETION`, `RATELIMIT_COMMENT_CREATION`, `RATELIMIT_COMMENT_DELETION`, `RATELIMIT_COMMENT_LOOKUP`, `RATELIMIT_COMMENT_SUGGESTIONS`, `RATELIMIT_LIKE_ACTIONS`, and `RATELIMIT_POSTS_FEED`) use the base Config values in development:

- `RATELIMIT_DEFAULT = '1000 per hour'` (10x base)
- `RATELIMIT_REGISTRATION = '100 per hour'` (20x base)
- `RATELIMIT_LOGIN = '100 per minute'` (10x base)
- `RATELIMIT_AUTH_ME = '300 per minute'` (5x base) - Development: Higher limit for testing
- `RATELIMIT_AUTH_PROFILE = '200 per hour'` (6.7x base) - Development: Higher limit for testing
- `RATELIMIT_AUTH_PASSWORD_REQUIREMENTS = '1000 per hour'` (8.3x base) - Development: Higher limit for testing
- `RATELIMIT_POST_CREATION = '200 per hour'` (10x base)
- `RATELIMIT_REEL_CREATION = '200 per hour'` (10x base)
- `RATELIMIT_REEL_DELETION = '150 per hour'` (10x base) - Development: Higher limit for testing
- `RATELIMIT_REELS_FEED = '1000 per hour'` (8.3x base) - Development: Higher limit for testing
- `RATELIMIT_REEL_LOOKUP = '1000 per hour'` (5x base) - Development: Higher limit for testing
- `RATELIMIT_FACT_CHECK = '300 per hour'` (10x base)
- `RATELIMIT_NOTIFICATIONS = '500 per hour'` (4.2x base)
- `RATELIMIT_NOTIFICATION_MUTATIONS = '300 per hour'` (5x base)
- `RATELIMIT_NOTIFICATION_STREAM = '60 per minute'` (6x base)
- `RATELIMIT_ANALYTICS = '200 per minute'` (6.7x base)
- `RATELIMIT_PRE_PROCESS = '200 per hour'` (6.7x base)
- `RATELIMIT_STATUS_CHECK = '500 per hour'` (8.3x base)
- `RATELIMIT_PROFILE_PICTURE = '100 per hour'` (10x base)
- `RATELIMIT_USER_PROFILE = '1000 per hour'` (8.3x base) - Development: Higher limit for testing
- `RATELIMIT_USER_POSTS = '1000 per hour'` (8.3x base) - Development: Higher limit for testing
- `RATELIMIT_USER_REELS = '1000 per hour'` (8.3x base) - Development: Higher limit for testing
- `RATELIMIT_POST_LOOKUP = '1000 per hour'` (5x base) - Development: Higher limit for testing
- `RATELIMIT_SOCIAL_ACTIONS = '500 per hour'` (8.3x base)
- `RATELIMIT_SOCIAL_FEED = '1000 per hour'` (8.3x base)
- `RATELIMIT_SOCIAL_LOOKUPS = '1000 per hour'` (5x base)
- `RATELIMIT_AI_SEARCH = '200 per hour'` (10x base)

**Note:** Rate limits not listed above use the base Config values in development. Development config has significantly higher rate limits (typically 5-10x) to allow for testing and development without hitting rate limits.

**Implementation:** `app/__init__.py` (lines 28-31)
```python
def get_rate_limit(limit_key):
    """Get rate limit from current app config"""
    from flask import current_app
    return lambda: current_app.config.get(limit_key, '100 per hour')
```

**Rate Limiter:** Flask-Limiter (`flask_limiter`)
- **Storage:** Redis (Database 3)
- **Strategy:** Fixed-window
- **Key Function:** `get_remote_address` (IP-based)

---

### Why `api_rate_limiter.py` Exists Separately?

**`api_rate_limiter.py`** is **NOT** for HTTP endpoints. It's specifically for **Gemini API rate limiting**:

1. **Different Purpose:**
   - Flask-Limiter: Limits HTTP requests to your backend endpoints
   - APIRateLimiter: Limits calls to external Gemini API service

2. **Different Limits:**
   - Flask-Limiter: Per-endpoint limits (e.g., "20 posts per hour")
   - APIRateLimiter: Per-model API limits (RPM, RPD, TPM - Requests/Minute, Requests/Day, Tokens/Minute)

3. **Multi-Model Support:**
   - `api_rate_limiter.py` tracks rate limits for multiple Gemini models simultaneously
   - Each model (gemini-2.5-pro, gemini-2.5-flash, etc.) has different rate limits
   - Uses sliding window algorithm (more accurate than fixed window)

4. **Token Tracking:**
   - Tracks token usage per model (TPM - Tokens Per Minute)
   - Prevents exceeding Gemini's token-based rate limits

**Example Usage:**
```python
# In gemini_service.py
from app.services.api_rate_limiter import get_rate_limiter
rate_limiter = get_rate_limiter()
rate_limiter.wait_if_needed(estimated_tokens, model_name='gemini-2.5-pro')
```

---

## 📋 Complete Endpoint List

### 🔵 Authentication Endpoints (`/api/auth`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/auth/register` | POST | **Public** | ✅ Yes | `RATELIMIT_REGISTRATION` | `app/routes/auth.py:160` | ❌ No | ❌ No | - | - | ❌ No |
| `/api/auth/login` | POST | **Public** | ✅ Yes | `RATELIMIT_LOGIN` | `app/routes/auth.py:246` | ❌ No | ❌ No | - | - | ❌ No |
| `/api/auth/password-requirements` | GET | **Public** | ✅ Yes | `RATELIMIT_AUTH_PASSWORD_REQUIREMENTS` | `app/routes/auth.py:305` | ✅ Yes | ❌ No | Decorator | Static configuration data, rarely changes | ❌ No |
| `/api/auth/me` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_AUTH_ME` | `app/routes/auth.py:348` | ✅ Yes | ✅ Yes | Decorator | Automatically invalidated when User model is updated (profile changes, picture upload/delete) | ❌ No |

**Details:**
- Registration: `5 per hour` (Production), `100 per hour` (Development)
- Login: `10 per minute` (Production), `100 per minute` (Development)
- Auth Me: `60 per minute` (Production), `300 per minute` (Development) - Frequently accessed endpoint
- Password Requirements: `120 per hour` (Production), `1000 per hour` (Development) - Static configuration endpoint
- Login has additional brute-force protection with account lockout (in-memory fallback if Redis unavailable)
- **Note:** Profile update endpoint moved to `/api/users/profile` (see User Endpoints section)

**Caching Strategy:**

**Password Requirements Endpoint (`GET /api/auth/password-requirements`):**
- **Backend Cache:** Cached for 3600 seconds (1 hour TTL)
- **Cache Key:** `auth:password_requirements`
- **Approach:** Decorator (`@cache.cached`)
- **Purpose:** Static configuration data that rarely changes, reduces database/processing load
- **Cache Invalidation:** ❌ No - Static data, no invalidation needed (cache expires naturally)

**Auth Me Endpoint (`GET /api/auth/me`):**
- **Backend Cache:** Cached for 60 seconds (TTL) using Flask-Caching decorator
- **Cache Key:** `auth:me:{user_id}` (auto-generated by Flask-Caching with custom key prefix function)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Reduces database load for frequently accessed current user data
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when User model is updated (profile changes, picture upload/delete)

**Cache Invalidation Details:**
- ✅ `PUT /api/users/profile`: Uses `invalidate_cache(model='User', operation='update', instance=user, changed_fields=['full_name', 'bio'])` - Automatically invalidates:
  - Auth Me cache (`auth:me:{user_id}*`) - So `/api/auth/me` returns fresh data after profile update
  - User profile cache (`user_profile:{username}:*`) - So `/api/users/<username>` returns fresh data after profile update
- ✅ `POST /api/users/profile-picture`: Invalidates `auth:me` and `user_profile` caches
- ✅ `DELETE /api/users/profile-picture`: Invalidates `auth:me` and `user_profile` caches

---

### 👤 User Endpoints (`/api/users`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/users/<username>` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_USER_PROFILE` | `app/routes/users.py:77` | ✅ Yes | ✅ Yes | Optimized Manual | Manual caching retained due to complex logic (skip cache for own profile, ETag generation, different Cache-Control headers) | ✅ Yes |
| `/api/users/profile` | PUT | **Secured** (JWT) | ✅ Yes | `RATELIMIT_AUTH_PROFILE` | `app/routes/users.py:189` | ❌ No | ✅ Yes | - | Invalidates `user_profile` cache when profile data (full_name, bio) is updated | ❌ No |
| `/api/users/<username>/posts` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_USER_POSTS` | `app/routes/users.py:232` | ✅ Yes | ✅ Yes | Decorator | Converted from manual to decorator-based caching for efficiency | ✅ Yes |
| `/api/users/<username>/reels` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_USER_REELS` | `app/routes/users.py:328` | ✅ Yes | ✅ Yes | Decorator | Converted from manual to decorator-based caching for efficiency | ✅ Yes |
| `/api/users/search` | GET | **Secured** (JWT) | ❌ No | - | - | ❌ No | - | - | - | ✅ Yes |
| `/api/users/<username>/ai-search` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_AI_SEARCH` | `app/routes/users.py:458` | ✅ Yes | ✅ Yes | Service | AI search service handles caching internally | ✅ Yes |
| `/api/users/profile-picture` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_PROFILE_PICTURE` | `app/routes/users.py:515` | ❌ No | ✅ Yes | - | Invalidates `user_profile` cache when profile picture is uploaded | ❌ No |
| `/api/users/profile-picture` | DELETE | **Secured** (JWT) | ✅ Yes | `RATELIMIT_PROFILE_PICTURE` | `app/routes/users.py:583` | ❌ No | ✅ Yes | - | Invalidates `user_profile` cache when profile picture is deleted | ❌ No |

**Note:** 
- `/api/users/search` endpoint is currently **commented out** in the codebase (`app/routes/users.py`) as it's not being used by the frontend yet. It will be enabled in future when frontend integration is needed. The endpoint is fully implemented and ready to use - just needs to be uncommented when required.

**Details:**
- User Profile: `120 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- User Posts: `120 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- User Reels: `120 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- AI Search: `20 per hour` (Production), `200 per hour` (Development)
- Profile Picture Upload: `10 per hour` (Production), `100 per hour` (Development)
- **Status:** ✅ All user endpoints now have auth enforced, rate limits defined, and cache/invalidation wiring documented.

**Caching Strategy:**

**User Profile Endpoint (`GET /api/users/<username>`):**
- **Backend Cache:** Cached for authenticated users (300s TTL, per-user cache)
- **Cache Key:** `user_profile:{username}:{current_user_id}`
- **Approach:** Optimized Manual caching (decorator not suitable due to complex logic)
- **Why Manual?** This endpoint has special requirements:
  1. Skip cache for users viewing their own profile (posts_count must be always fresh)
  2. Generate ETag including `posts_count` for accurate browser cache invalidation
  3. Set different Cache-Control headers based on profile ownership
  4. These requirements are difficult to implement cleanly with decorator-based caching
- **Purpose:**
  1. Returns user profile data (username, full_name, bio, profile_picture, posts_count, etc.)
  2. Provides personalized data (is_following status) based on current logged-in user
- **Browser Cache:**
  - Own profile (authenticated): `Cache-Control: no-cache, must-revalidate` (always fresh)
  - Other profiles: `Cache-Control: public, max-age=300` (5 minutes)
- **ETag:** Includes `user_id`, `updated_at`, `is_following`, and **`posts_count`** for accurate cache invalidation
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when User model changes, Post/Reel created/deleted, or follow/unfollow occurs
- **Anonymous Mode Support:** ✅ Yes - Future implementation will:
  - Accept `X-Anonymous-Mode: true` header from frontend
  - Return same data (for UI consistency)
  - Disable tracking (view history, analytics) when anonymous mode is ON
  - Still provide `is_following` status (needed for UI)
  - Use same cache key (personalized data required)

**Cache Invalidation Details:**
- ✅ **Centralized System**: All cache invalidations use `invalidate_cache()` from `app/services/cache_invalidation_service.py`
- ✅ `PUT /api/users/profile`: Uses `invalidate_cache(model='User', operation='update', instance=user, changed_fields=['full_name', 'bio'])` - Automatically invalidates:
  - User profile cache (`user_profile:{username}:*`) - So `/api/users/<username>` returns fresh data after profile update
  - Auth Me cache (`auth:me:{user_id}*`) - So `/api/auth/me` returns fresh data after profile update
- ✅ `POST /api/users/profile-picture`: Uses `invalidate_cache(model='User', operation='update', instance=user)` - Automatically invalidates user profile cache and auth:me cache
- ✅ `DELETE /api/users/profile-picture`: Uses `invalidate_cache(model='User', operation='update', instance=user)` - Automatically invalidates user profile cache and auth:me cache

**User Posts Endpoint (`GET /api/users/<username>/posts`):**
- **Backend Cache:** Cached for 60 seconds (TTL, per-user, per-page cache)
- **Cache Key:** `user_posts:{username}:{current_user_id}:{page}:{per_page}` (auto-generated with query_string=True)
- **Approach:** Decorator-based caching (`@cache.cached()`) - **Converted from manual caching for efficiency**
- **Decorator:** `@cache.cached(timeout=60, key_prefix=make_user_posts_cache_key, query_string=True)`
- **Key Prefix Function:** `make_user_posts_cache_key(username)` - Generates personalized cache key including user_id
- **Purpose:**
  1. Returns paginated list of posts by a specific user
  2. Provides personalized data (is_liked status) based on current logged-in user
  3. Includes fact-check information for each post
  4. Reduces database load for frequently accessed user posts list
- **Benefits of Decorator Approach:**
  - Less code (removed ~15 lines of manual cache management)
  - Automatic cache key generation with query params
  - Flask-Caching handles all cache logic automatically
  - Cleaner and more maintainable
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when Post is created/deleted (affects author's posts list)
- **Anonymous Mode Support:** ✅ Yes - Future implementation will:
  - Accept `X-Anonymous-Mode: true` header from frontend
  - Return same data (for UI consistency)
  - Disable tracking (view history, analytics) when anonymous mode is ON
  - Still provide `is_liked` status (needed for UI)
  - Use same cache key (personalized data required)

**User Reels Endpoint (`GET /api/users/<username>/reels`):**
- **Backend Cache:** Cached for 60 seconds (TTL, per-user, per-page cache)
- **Cache Key:** `user_reels:{username}:{current_user_id}:{page}:{per_page}` (auto-generated with query_string=True)
- **Approach:** Decorator-based caching (`@cache.cached()`) - **Converted from manual caching for efficiency**
- **Decorator:** `@cache.cached(timeout=60, key_prefix=make_user_reels_cache_key, query_string=True)`
- **Key Prefix Function:** `make_user_reels_cache_key(username)` - Generates personalized cache key including user_id
- **Purpose:**
  1. Returns paginated list of reels by a specific user
  2. Provides personalized data (is_liked status) based on current logged-in user
  3. Includes fact-check information for each reel
  4. Reduces database load for frequently accessed user reels list
- **Benefits of Decorator Approach:**
  - Less code (removed ~15 lines of manual cache management)
  - Automatic cache key generation with query params
  - Flask-Caching handles all cache logic automatically
  - Cleaner and more maintainable
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when Reel is created/deleted (affects author's reels list)
- **Anonymous Mode Support:** ✅ Yes - Future implementation will:
  - Accept `X-Anonymous-Mode: true` header from frontend
  - Return same data (for UI consistency)
  - Disable tracking (view history, analytics) when anonymous mode is ON
  - Still provide `is_liked` status (needed for UI)
  - Use same cache key (personalized data required)

**Cache Invalidation Details (User Posts):**
- ✅ `POST /api/posts/`: Uses `invalidate_cache(model='Post', operation='create', instance=post)` - Automatically invalidates:
  - Analytics caches (`analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`)
  - Author's user profile cache (`user_profile:{username}:*`) - Posts count changes
  - Author's user posts cache (`user_posts:{username}:*`) - **New post added to list (decorator-based cache)**
  - Posts feed cache (`posts_feed:*`) - New post appears in feed
  - Author's AI search cache (`ai_search:{username}:*`) - New post changes search results
- ✅ `DELETE /api/posts/<post_id>`: Uses `invalidate_cache(model='Post', operation='delete', instance=post)` - Automatically invalidates:
  - Analytics caches
  - Author's user profile cache - Posts count decreases
  - Author's user posts cache - **Post removed from list (decorator-based cache)**
  - Posts feed cache - Post removed from feed
  - Author's AI search cache - Post removal affects search results

**Cache Invalidation Details (User Reels):**
- ✅ `POST /api/reels/`: Uses `invalidate_cache(model='Reel', operation='create', instance=reel)` - Automatically invalidates:
  - Analytics caches (`analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`)
  - Author's user profile cache (`user_profile:{username}:*`) - Posts count changes
  - Author's user reels cache (`user_reels:{username}:*`) - **New reel added to list (decorator-based cache)**
  - Author's AI search cache (`ai_search:{username}:*`) - New reel changes search results
- ✅ `DELETE /api/reels/<reel_id>`: Uses `invalidate_cache(model='Reel', operation='delete', instance=reel)` - Automatically invalidates:
  - Analytics caches
  - Author's user profile cache - Posts count decreases
  - Author's user reels cache - **Reel removed from list (decorator-based cache)**
  - Author's AI search cache - Reel removal affects search results

**AI Search Endpoint (`POST /api/users/<username>/ai-search`):**
- **Backend Cache:** Cached for 60 seconds (TTL, per-user, per-query cache)
- **Cache Key:** `ai_search:{username}:{query_hash}` (query is hashed to handle variations)
- **Approach:** Manual caching (per-user, per-query cache)
- **Purpose:** 
  1. AI-powered semantic search through user's posts and reels
  2. Supports **structured filters** (latest N, verified only, posts vs reels, date ranges) before semantic ranking
  3. Uses Gemini AI for intelligent content matching when semantic intent is detected
  4. Falls back to **structured-only mode** when the query only contains filters (no embeddings needed)
  5. **Cost Optimization:** Caching saves expensive AI API calls (Gemini charges per request)
  6. **Performance:** Reduces database load (fetching 500+ posts/reels)
- **Implementation:** Controller delegates to `AiSearchService` (`app/services/ai_search_service.py`) which parses intent, applies SQL filters (verification, processing, fact-check, engagement, edit state, explicit/relative date ranges), and performs hybrid ranking. Full architecture—including flow charts and embedding lifecycle—is documented in `AI_SEARCH_IMPLEMENTATION.md`.
- **Realtime phrasing:** Common user language like “disputed”, “fake”, “spam”, “under review”, “controversial”, “3 days back”, “between 1 jan 2025 and 30 dec 2025”, etc. is normalized into verification/fact-check/date filters so casual searches stay accurate without requiring exact keywords or ISO dates.
- **Response Metadata:**
  - `search_method`: `structured_filters`, `hybrid_structured_semantic`, or `vector_embeddings`
  - `structured_filters`: List of parsed filters applied to the request
  - `scope`: Which content types (posts/reels) were searched
  - `semantic_query_used`: Residual query text passed to embeddings (if any)
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when Post/Reel is created/deleted (affects search results)
- **Why Cache?** 
  - AI API calls are expensive (Gemini charges per request)
  - Database queries are heavy (500+ posts/reels)
  - Users might search same query multiple times (typos, refining search)
  - Short TTL (60s) ensures freshness while saving costs
- **Anonymous Mode Support:** ✅ Yes - Future implementation will:
  - Accept `X-Anonymous-Mode: true` header from frontend
  - Return same search results (for UI consistency)
  - Disable tracking (search history, analytics) when anonymous mode is ON
  - Use same cache key (search results are user-specific, not viewer-specific)

**Cache Invalidation Details (AI Search):**
- ✅ `POST /api/posts/`: Uses `invalidate_cache(model='Post', operation='create', instance=post)` - Automatically invalidates:
  - Author's AI search cache (`ai_search:{username}:*`) - New post changes search results
- ✅ `DELETE /api/posts/<post_id>`: Uses `invalidate_cache(model='Post', operation='delete', instance=post)` - Automatically invalidates:
  - Author's AI search cache - Post removed affects search results
- ✅ `POST /api/reels/`: Uses `invalidate_cache(model='Reel', operation='create', instance=reel)` - Automatically invalidates:
  - Author's AI search cache (`ai_search:{username}:*`) - New reel changes search results
- ✅ `DELETE /api/reels/<reel_id>`: Uses `invalidate_cache(model='Reel', operation='delete', instance=reel)` - Automatically invalidates:
  - Author's AI search cache - Reel removed affects search results

---

### 📝 Post Endpoints (`/api/posts`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/posts/` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_POST_CREATION` | `app/routes/posts.py:30` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (platform, trending, fact_check) and author's `user_profile` cache (posts_count changes) | ❌ No |
| `/api/posts/` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_POSTS_FEED` | `app/routes/posts.py:193` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' feed caches when posts are created/deleted, liked/unliked, or verification_status changes | ✅ Yes |
| `/api/posts/<post_id>` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_POST_LOOKUP` | `app/routes/posts.py:269` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' single post caches when post is updated/deleted, liked/unliked, commented on, or verification_status changes | ✅ Yes |
| `/api/posts/<post_id>/processing-status/stream` | GET | **Secured** (JWT via query) | ✅ Yes | `RATELIMIT_STATUS_CHECK` | `app/routes/posts.py:302` | ❌ No | ❌ No | - | - | ❌ No |
| `/api/posts/<post_id>` | DELETE | **Secured** (JWT) | ✅ Yes | `RATELIMIT_POST_DELETION` | `app/routes/posts.py:449` | ❌ No | ✅ Yes | Service | Invalidates analytics caches and author's `user_profile` cache (posts_count decreases) | ❌ No |
| `/api/posts/<post_id>/comments` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_CREATION` | `app/routes/posts.py:492` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending, platform stats change with new comments) | ❌ No |
| `/api/posts/<post_id>/comments` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_LOOKUP` | `app/routes/posts.py:567` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' comment caches when comments are created/deleted for that post | ✅ Yes |
| `/api/posts/<post_id>/comment-suggestions` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_SUGGESTIONS` | `app/routes/posts.py:613` | ✅ Yes | ✅ Yes | Decorator | Invalidates when post caption changes (if post editing is added). Suggestions are deterministic per post caption. | ❌ No |
| `/api/posts/<post_id>/like` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_LIKE_ACTIONS` | `app/routes/posts.py:642` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending content based on engagement changes) | ❌ No |
| `/api/posts/<post_id>/unlike` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_LIKE_ACTIONS` | `app/routes/posts.py:705` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending content based on engagement changes) | ❌ No |
| `/api/posts/comments/<comment_id>` | DELETE | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_DELETION` | `app/routes/posts.py:758` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending, platform stats change when comments deleted) | ❌ No |

**Details:**
- Post Creation: `20 per hour` (Production), `200 per hour` (Development)
- Post Deletion: `15 per hour` (Production), `150 per hour` (Development) - More restrictive than creation since it's destructive
- Comment Creation: `60 per hour` (Production), `600 per hour` (Development) - Comments are lighter weight, allow more frequent creation
- Comment Deletion: `50 per hour` (Production), `500 per hour` (Development) - Slightly more restrictive than creation since it's destructive
- Posts Feed: `120 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- Like/Unlike Actions: `120 per hour` (Production), `1200 per hour` (Development) - Allow frequent interactions while preventing spam
- Status Check: `60 per hour` (Production), `500 per hour` (Development)
- SSE stream uses JWT authentication via query parameter (`?token=...`)

**Posts Feed Endpoint (`GET /api/posts/`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `posts_feed:{user_id}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns paginated feed of verified posts with personalized like status
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Posts are created (new content in feed)
  - Posts are deleted (removed from feed)
  - Posts are liked/unliked (`is_liked` status changes)
  - Post `verification_status` changes (`pending` → `verified`, so they appear in feed)
  - Comments are added/deleted (engagement changes)

**Single Post Endpoint (`GET /api/posts/<post_id>`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-post (120s TTL) using Flask-Caching decorator
- **Cache Key:** `post:user:{user_id}view:app.routes.posts.get_post:{post_id}` (auto-generated by Flask-Caching with function arguments)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns single post details with personalized `is_liked` status and fact-check information
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Post is updated or deleted (post data changes or removed)
  - Post is liked/unliked (`is_liked` status changes for all users viewing this post)
  - Comments are added/deleted (affects `comments_count`)
  - Post `verification_status` changes (affects verification status display)

**Cache Invalidation:**
- ✅ `POST /api/posts/`: Uses `invalidate_cache(model='Post', operation='create', instance=post)` - Automatically invalidates:
  - Analytics caches (`analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`)
  - Author's user profile cache (`user_profile:{username}:*`)
- ✅ `DELETE /api/posts/<post_id>`: Uses `invalidate_cache(model='Post', operation='delete', instance=post)` - Automatically invalidates analytics + author's profile cache
- ✅ `POST /api/posts/<post_id>/like`: Uses `invalidate_cache(model='Like', operation='create', instance=like)` - Automatically invalidates analytics cache
- ✅ `POST /api/posts/<post_id>/unlike`: Uses `invalidate_cache(model='Like', operation='delete', instance=like)` - Automatically invalidates analytics cache
- ✅ `POST /api/posts/<post_id>/comments`: Uses `invalidate_cache(model='Comment', operation='create', instance=comment)` - Automatically invalidates:
  - Analytics cache
  - Posts feed cache - Comment count changes
  - Single post cache - Comment count changes
  - Post comments cache - New comment added
- ✅ `DELETE /api/posts/comments/<comment_id>`: Uses `invalidate_cache(model='Comment', operation='delete', instance=comment)` - Automatically invalidates:
  - Analytics cache
  - Posts feed cache - Comment count changes
  - Single post cache - Comment count changes
  - Post comments cache - Comment removed

---

### 🎬 Reel Endpoints (`/api/reels`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|---------------------|----------------|
| `/api/reels/` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_REEL_CREATION` | `app/routes/reels.py:28` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (platform, trending, fact_check) and author's `user_profile` cache (posts_count changes) | ❌ No |
| `/api/reels/` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_REELS_FEED` | `app/routes/reels.py:142` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' feed caches when reels are created/deleted, liked/unliked, or verification_status changes | ✅ Yes |
| `/api/reels/<reel_id>` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_REEL_LOOKUP` | `app/routes/reels.py:211` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' single reel caches when reel is updated/deleted, liked/unliked, commented on, or verification_status changes | ✅ Yes |
| `/api/reels/<reel_id>/processing-status/stream` | GET | **Secured** (JWT via query) | ✅ Yes | `RATELIMIT_STATUS_CHECK` | `app/routes/reels.py:242` | ❌ No | ❌ No | - | - | ❌ No |
| `/api/reels/<reel_id>` | DELETE | **Secured** (JWT) | ✅ Yes | `RATELIMIT_REEL_DELETION` | `app/routes/reels.py:390` | ❌ No | ✅ Yes | Service | Invalidates analytics caches and author's `user_profile` cache (posts_count decreases) | ❌ No |
| `/api/reels/<reel_id>/comments` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_CREATION` | `app/routes/reels.py:451` | ❌ No | ✅ Yes | Service | Invalidates analytics caches, reels feed cache, single reel cache, and reel comments cache when comments are created | ❌ No |
| `/api/reels/<reel_id>/comments` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_LOOKUP` | `app/routes/reels.py:507` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' comment caches when comments are created/deleted for that reel | ✅ Yes |
| `/api/reels/<reel_id>/comment-suggestions` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_SUGGESTIONS` | `app/routes/reels.py:542` | ✅ Yes | ✅ Yes | Decorator | Invalidates when reel caption changes (if reel editing is added). Suggestions are deterministic per reel caption. | ❌ No |
| `/api/reels/<reel_id>/like` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_LIKE_ACTIONS` | `app/routes/reels.py:566` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending content based on engagement changes) | ❌ No |
| `/api/reels/<reel_id>/unlike` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_LIKE_ACTIONS` | `app/routes/reels.py:621` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending content based on engagement changes) | ❌ No |
| `/api/reels/comments/<comment_id>` | DELETE | **Secured** (JWT) | ✅ Yes | `RATELIMIT_COMMENT_DELETION` | `app/routes/reels.py:665` | ❌ No | ✅ Yes | Service | Invalidates analytics caches (trending, platform stats change when comments deleted) | ❌ No |

**Details:**
- Reel Creation: `20 per hour` (Production), `200 per hour` (Development)
- Reel Deletion: `15 per hour` (Production), `150 per hour` (Development) - More restrictive than creation since it's destructive
- Reels Feed: `120 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- Reel Lookup: `200 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- Comment Creation: `60 per hour` (Production), `600 per hour` (Development) - Comments are lighter weight, allow more frequent creation
- Comment Deletion: `50 per hour` (Production), `500 per hour` (Development) - Slightly more restrictive than creation since it's destructive
- Comment Lookup: `120 per hour` (Production), `1000 per hour` (Development) - Frequently accessed endpoint
- Comment Suggestions: `60 per hour` (Production), `600 per hour` (Development) - AI-generated suggestions
- Like/Unlike Actions: `120 per hour` (Production), `1200 per hour` (Development) - Allow frequent interactions while preventing spam
- Status Check: `60 per hour` (Production), `500 per hour` (Development)
- SSE stream uses JWT authentication via query parameter (`?token=...`)

**Reels Feed Endpoint (`GET /api/reels/`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `reels_feed:{user_id}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns paginated feed of verified reels with personalized like status
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Reels are created (new content in feed)
  - Reels are deleted (removed from feed)
  - Reels are liked/unliked (`is_liked` status changes)
  - Reel `verification_status` changes (`pending` → `verified`, so they appear in feed)
  - Comments are added/deleted (engagement changes)

**Single Reel Endpoint (`GET /api/reels/<reel_id>`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-reel (120s TTL) using Flask-Caching decorator
- **Cache Key:** `reel:user:{user_id}view:app.routes.reels.get_reel:{reel_id}` (auto-generated by Flask-Caching with function arguments)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns single reel details with personalized `is_liked` status and fact-check information
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Reel is updated or deleted (reel data changes or removed)
  - Reel is liked/unliked (`is_liked` status changes for all users viewing this reel)
  - Comments are added/deleted (affects `comments_count`)
  - Reel `verification_status` changes (affects verification status display)

**Reel Comments Endpoint (`GET /api/reels/<reel_id>/comments`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `reel_comments:user:{user_id}:{reel_id}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns paginated comments for a reel with personalized data
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when comments are created/deleted for that reel

**Reel Comment Suggestions Endpoint (`GET /api/reels/<reel_id>/comment-suggestions`) Caching Strategy:**
- **Backend Cache:** Cached for 3600 seconds (1 hour TTL) using Flask-Caching decorator
- **Cache Key:** `reel_comment_suggestions:{reel_id}` (auto-generated by Flask-Caching)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** AI-generated comment suggestions based on reel caption
- **Cache Invalidation:** ✅ Yes - Invalidates when reel caption changes (if reel editing is added). Suggestions are deterministic per reel caption.

**Cache Invalidation:**
- ✅ `POST /api/reels/`: Uses `invalidate_cache(model='Reel', operation='create', instance=reel)` - Automatically invalidates:
  - Analytics caches (`analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`)
  - Author's user profile cache (`user_profile:{username}:*`)
  - Author's user reels cache (`user_reels:{username}:*`) - New reel added to list
  - Reels feed cache (`reels_feed:*`) - New reel appears in feed
  - Author's AI search cache (`ai_search:{username}:*`) - New reel changes search results
- ✅ `DELETE /api/reels/<reel_id>`: Uses `invalidate_cache(model='Reel', operation='delete', instance=reel)` - Automatically invalidates:
  - Analytics caches
  - Author's user profile cache - Posts count decreases
  - Author's user reels cache - Reel removed from list
  - Reels feed cache - Reel removed from feed
  - Single reel cache - Reel data removed
  - Author's AI search cache - Reel removal affects search results
- ✅ `POST /api/reels/<reel_id>/like`: Uses `invalidate_cache(model='Like', operation='create', instance=like)` - Automatically invalidates:
  - Analytics cache
  - Reels feed cache - Like count changes for all users
  - Single reel cache - Like status and count change for all users
- ✅ `POST /api/reels/<reel_id>/unlike`: Uses `invalidate_cache(model='Like', operation='delete', instance=like)` - Automatically invalidates:
  - Analytics cache
  - Reels feed cache - Like count changes for all users
  - Single reel cache - Like status and count change for all users
- ✅ `POST /api/reels/<reel_id>/comments`: Uses `invalidate_cache(model='Comment', operation='create', instance=comment)` - Automatically invalidates:
  - Analytics cache
  - Reels feed cache - Comment count changes
  - Single reel cache - Comment count changes
  - Reel comments cache - New comment added
- ✅ `DELETE /api/reels/comments/<comment_id>`: Uses `invalidate_cache(model='Comment', operation='delete', instance=comment)` - Automatically invalidates:
  - Analytics cache
  - Reels feed cache - Comment count changes
  - Single reel cache - Comment count changes
  - Reel comments cache - Comment removed

---

### 👥 Social Endpoints (`/api/social`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/social/follow/<username>` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_ACTIONS` | `app/routes/social.py:10` | ❌ No | ✅ Yes | Service | Invalidates both users' `user_profile` caches (followers_count/following_count change) and analytics caches | ❌ No |
| `/api/social/unfollow/<username>` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_ACTIONS` | `app/routes/social.py:65` | ❌ No | ✅ Yes | Service | Invalidates both users' `user_profile` caches (followers_count/following_count change) and analytics caches | ❌ No |
| `/api/social/followers/<username>` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_LOOKUPS` | `app/routes/social.py:117` | ✅ Yes | ✅ Yes | Decorator | Invalidates followers cache when follow/unfollow actions occur (followers_count changes) | ✅ Yes |
| `/api/social/following/<username>` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_LOOKUPS` | `app/routes/social.py:143` | ✅ Yes | ✅ Yes | Decorator | Invalidates following cache when follow/unfollow actions occur (following_count changes) | ✅ Yes |
| `/api/social/feed` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_FEED` | `app/routes/social.py:185` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' feed caches when posts/reels are created/deleted, liked/unliked, commented on, or verification_status changes. Also invalidates specific user's feed when they follow/unfollow. | ✅ Yes |
| `/api/social/explore` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_FEED` | `app/routes/social.py:303` | ✅ Yes | ✅ Yes | Decorator | Invalidates all users' explore caches when posts/reels are created/deleted, liked/unliked, commented on, or verification_status changes (affects engagement scores and trending list) | ✅ Yes |

**Details:**
- Social Actions (follow/unfollow): `60 per hour` (Production), `500 per hour` (Development)
- Social Lookups (followers/following): `200 per hour` (Production), `1000 per hour` (Development)
- Social Feed: `120 per hour` (Production), `1000 per hour` (Development)

**Followers Endpoint (`GET /api/social/followers/<username>`) Caching Strategy:**
- **Backend Cache:** Cached per-username, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `social_followers:{username}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns paginated list of users who follow a specific user
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when follow/unfollow actions occur (affects followers list)

**Following Endpoint (`GET /api/social/following/<username>`) Caching Strategy:**
- **Backend Cache:** Cached per-username, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `social_following:{username}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns paginated list of users that a specific user is following
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when follow/unfollow actions occur (affects following list)

**Social Feed Endpoint (`GET /api/social/feed`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `social_feed:{user_id}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns personalized feed from followed users (posts and reels) with personalized `is_liked` status
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Posts/reels are created/deleted (new/removed content from followed users)
  - Posts/reels are liked/unliked (`is_liked` status changes)
  - Post/reel verification_status changes (`pending` → `verified`, so they appear in feed)
  - Comments are added/deleted (affects engagement)
  - User follows/unfollows (changes followed_ids list, affects which content appears)

**Social Explore Endpoint (`GET /api/social/explore`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `social_explore:{user_id}:{page}:{per_page}` (auto-generated by Flask-Caching with `query_string=True`)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns trending content sorted by engagement (likes_count + comments_count) with personalized `is_liked` status
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Posts/reels are created/deleted (affects trending list)
  - Posts/reels are liked/unliked (affects engagement score AND `is_liked` status)
  - Post/reel verification_status changes (affects which content appears)
  - Comments are added/deleted (affects engagement score)

**Cache Invalidation:**
- ✅ `POST /api/social/follow/<username>`: Uses `invalidate_cache(model='User', operation='update', ...)` - Automatically invalidates:
  - Analytics caches (`analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`) - Follow count changes affect platform stats
  - Follower's user profile cache (`user_profile:{follower_username}:*`) - Following count increases
  - Followed user's profile cache (`user_profile:{followed_username}:*`) - Followers count increases
  - Follower's following cache (`social_following:{follower_username}:*`) - Following list changes
  - Followed user's followers cache (`social_followers:{followed_username}:*`) - Followers list changes
  - Follower's social feed cache (`social_feed:{follower_id}:*`) - Feed now includes followed user's content
- ✅ `POST /api/social/unfollow/<username>`: Uses `invalidate_cache(model='User', operation='update', ...)` - Automatically invalidates:
  - Analytics caches - Follow count changes affect platform stats
  - Unfollower's user profile cache - Following count decreases
  - Unfollowed user's profile cache - Followers count decreases
  - Unfollower's following cache - Following list changes
  - Unfollowed user's followers cache - Followers list changes
  - Unfollower's social feed cache - Feed content changes (no longer includes unfollowed user's content)
  - Unfollower's following cache - Following list changes
  - Unfollowed user's followers cache - Followers list changes

---

### ✅ Fact-Check Endpoints (`/api/fact-check`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/fact-check/post/<post_id>` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_FACT_CHECK` | `app/routes/fact_check.py:17` | ❌ No | ✅ Yes* | Service | Invalidates analytics caches after Celery task completes (fact-check status changes) | ❌ No |
| `/api/fact-check/reel/<reel_id>` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_FACT_CHECK` | `app/routes/fact_check.py:65` | ❌ No | ✅ Yes* | Service | Invalidates analytics caches after Celery task completes (fact-check status changes) | ❌ No |
| `/api/fact-check/post/<post_id>/status` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_STATUS_CHECK` | `app/routes/fact_check.py:119` | ✅ Yes | ✅ Yes | Manual | Invalidates status cache when FactCheck model is created/updated or Post verification_status changes | ✅ Yes |
| `/api/fact-check/reel/<reel_id>/status` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_STATUS_CHECK` | `app/routes/fact_check.py:171` | ✅ Yes | ✅ Yes | Manual | Invalidates status cache when FactCheck model is created/updated or Reel verification_status changes | ✅ Yes |
| `/api/fact-check/post/<post_id>/approve` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_FACT_CHECK` | `app/routes/fact_check.py:176` | ❌ No | ✅ Yes | Service | Invalidates analytics cache (publish/apply_ai_fix) or analytics + `user_profile` cache (cancel action deletes post) | ❌ No |
| `/api/fact-check/reel/<reel_id>/approve` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_FACT_CHECK` | `app/routes/fact_check.py:255` | ❌ No | ✅ Yes | Service | Invalidates analytics cache (publish/apply_ai_fix) or analytics + `user_profile` cache (cancel action deletes reel) | ❌ No |
| `/api/fact-check/my-reports` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_SOCIAL_LOOKUPS` | `app/routes/fact_check.py:390` | ✅ Yes | ✅ Yes | Decorator | Invalidates reports cache when FactCheck model is created/updated/deleted for user's content or verification_status changes | ❌ No |
| `/api/fact-check/test-gemini` | GET | **Secured** (JWT) | ❌ No | - | - | ❌ No | ❌ No | - | Debug endpoint, no caching needed | ❌ No |

**Details:**
- Fact-Check Trigger: `30 per hour` (Production), `300 per hour` (Development)
- Status Check: `60 per hour` (Production), `500 per hour` (Development)
- Approve Actions: `30 per hour` (Production), `300 per hour` (Development)
- My-Reports: `200 per hour` (Production), `1000 per hour` (Development)
- *Cache invalidation for fact-check triggers happens in Celery background tasks after completion via explicit cache invalidation calls

**Endpoint Analysis:**

**1. `/api/fact-check/post/<post_id>` (POST) - Trigger Fact-Check**
- **Purpose:** Dispatches a Celery background task to fact-check a post
- **Caching:** ❌ No - Write operation that dispatches async task
- **Rate Limiting:** ✅ Yes - `RATELIMIT_FACT_CHECK` (30/hour production, 300/hour development)
- **Cache Invalidation:** ✅ Yes - Handled in Celery task after fact-check completes
- **Status:** ✅ Complete

**2. `/api/fact-check/reel/<reel_id>` (POST) - Trigger Fact-Check**
- **Purpose:** Dispatches a Celery background task to fact-check a reel
- **Caching:** ❌ No - Write operation that dispatches async task
- **Rate Limiting:** ✅ Yes - `RATELIMIT_FACT_CHECK` (30/hour production, 300/hour development)
- **Cache Invalidation:** ✅ Yes - Handled in Celery task after fact-check completes
- **Status:** ✅ Complete

**3. `/api/fact-check/post/<post_id>/status` (GET) - Get Fact-Check Status**
- **Purpose:** Returns current fact-check status and verification status for a post (may be polled frequently during fact-checking)
- **Caching:** ✅ Yes - **Dynamic TTL** using manual cache.set():
  - `15 seconds` while processing (fact_check is null or processing_status != 'complete')
  - `3600 seconds (1 hour)` after completion (fact_check exists and processing_status = 'complete')
- **Rate Limiting:** ✅ Yes - `RATELIMIT_STATUS_CHECK` (60/hour production, 500/hour development)
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when FactCheck model is created/updated or Post verification_status changes
- **Cache Key Pattern:** `fact_check_status:post:{post_id}` (not personalized, same for all viewers)
- **Query Optimization:** ✅ Yes - Uses indexed queries (idx_factcheck_post, idx_factcheck_created) for efficient lookups
- **Status:** ✅ Complete - Fully optimized with caching, rate limiting, and cache invalidation

**4. `/api/fact-check/reel/<reel_id>/status` (GET) - Get Fact-Check Status**
- **Purpose:** Returns current fact-check status and verification status for a reel (may be polled frequently during fact-checking)
- **Caching:** ✅ Yes - **Dynamic TTL** using manual cache.set():
  - `15 seconds` while processing (fact_check is null or processing_status != 'complete')
  - `3600 seconds (1 hour)` after completion (fact_check exists and processing_status = 'complete')
- **Rate Limiting:** ✅ Yes - `RATELIMIT_STATUS_CHECK` (60/hour production, 500/hour development)
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when FactCheck model is created/updated or Reel verification_status changes
- **Cache Key Pattern:** `fact_check_status:reel:{reel_id}` (not personalized, same for all viewers)
- **Query Optimization:** ✅ Yes - Uses indexed queries (idx_factcheck_reel, idx_factcheck_created) for efficient lookups
- **Status:** ✅ Complete - Fully optimized with caching, rate limiting, and cache invalidation

**5. `/api/fact-check/post/<post_id>/approve` (POST) - Approve Post**
- **Purpose:** Approve/reject post after reviewing fact-check results (publish_as_is, apply_ai_fix, cancel)
- **Caching:** ❌ No - Write operation
- **Rate Limiting:** ✅ Yes - `RATELIMIT_FACT_CHECK` (30/hour production, 300/hour development)
- **Cache Invalidation:** ✅ Yes - Implemented correctly with centralized system
- **Status:** ✅ Complete - Rate limiting added, cache invalidation working

**6. `/api/fact-check/reel/<reel_id>/approve` (POST) - Approve Reel**
- **Purpose:** Approve/reject reel after reviewing fact-check results (publish_as_is, apply_ai_fix, cancel)
- **Caching:** ❌ No - Write operation
- **Rate Limiting:** ✅ Yes - `RATELIMIT_FACT_CHECK` (30/hour production, 300/hour development)
- **Cache Invalidation:** ✅ Yes - Implemented correctly with centralized system
- **Status:** ✅ Complete - Rate limiting added, cache invalidation working

**7. `/api/fact-check/my-reports` (GET) - Get User's Fact-Check Reports**
- **Purpose:** Returns paginated list of all fact-check reports for current user's posts and reels
- **Response:** Simplified response with only essential fields:
  - `id` - Post/Reel ID (for navigation & unique key)
  - `type` - "post" or "reel"
  - `processing_status` - "pending", "processing", "complete", etc.
  - `verification_status` - "verified", "disputed", "unverified", etc.
  - `caption` - Post/Reel caption (for display)
  - `created_at` - ISO date string (for sorting/display)
  - **Removed:** `image_url`, `video_url`, `thumbnail_url`, `fact_check` object (not used by frontend)
- **Caching:** ✅ Yes - `60 seconds TTL` using Flask-Caching decorator, per-user, per-page cache
- **Rate Limiting:** ✅ Yes - `RATELIMIT_SOCIAL_LOOKUPS` (200/hour production, 1000/hour development)
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when Post/Reel verification_status or processing_status changes
- **Cache Key Pattern:** `fact_check_reports:{user_id}:{page}:{per_page}` (auto-generated with query_string=True)
- **Query Optimization:** ✅ Yes - **Highly optimized** - No longer joins FactCheck table (removed ~50% of query complexity)
- **Status:** ✅ Complete - Fully optimized with simplified response, caching, rate limiting, and cache invalidation

**8. `/api/fact-check/test-gemini` (GET) - Test Gemini API**
- **Purpose:** Debug endpoint to test Gemini API configuration (development only)
- **Caching:** ❌ No - Debug endpoint
- **Rate Limiting:** ❌ No - Debug endpoint (disabled in production)
- **Status:** ✅ Complete (correctly secured for development only)

**Status Endpoints Caching Strategy:**
- **Backend Cache:** Cached for 15 seconds (TTL) using Flask-Caching decorator
- **Cache Key:** `fact_check_status*view:app.routes.fact_check.get_post_fact_check_status*` or `get_reel_fact_check_status*` (auto-generated by Flask-Caching)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Reduces database load for frequently polled status endpoints during fact-checking process
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - FactCheck model is created/updated (status changes)
  - Post/Reel verification_status changes (affects verification status display)
- **Query Optimization:** Uses indexed queries for efficient lookups

**My-Reports Endpoint Caching Strategy:**
- **Backend Cache:** Cached per-user, per-page (60s TTL) using Flask-Caching decorator
- **Cache Key:** `fact_check_reports:{user_id}:{page}:{per_page}` (auto-generated with query_string=True)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns paginated list of all fact-check reports for current user's posts and reels
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - FactCheck model is created/updated/deleted for user's content
  - Post/Reel verification_status changes (affects verification status in reports)
- **Query Optimization:** ✅ Yes - Optimized with batch fetching using subquery joins to reduce N+1 queries

**Cache Invalidation:**
- ✅ `POST /api/fact-check/post/<post_id>/approve`: Uses `invalidate_cache(model='Post', ...)` or `invalidate_cache(model='FactCheck', ...)` depending on action:
  - `publish_as_is` / `apply_ai_fix`: Invalidates analytics cache, status cache, and reports cache (Post/FactCheck model update)
  - `cancel`: Invalidates analytics cache + author's profile cache (Post model delete)
- ✅ `POST /api/fact-check/reel/<reel_id>/approve`: Uses `invalidate_cache(model='Reel', ...)` or `invalidate_cache(model='FactCheck', ...)` - Same behavior as post approval
- ✅ **Background Tasks:** Celery tasks (`fact_check_post_task`, `fact_check_reel_task`) use explicit cache invalidation via `_invalidate_fact_check_cache()` helper function after FactCheck creation/update:
  - Invalidates status cache (`*view:app.routes.fact_check.get_post_fact_check_status*` or `get_reel_fact_check_status*`)
  - Invalidates reports cache (`fact_check_reports:{user_id}:*`) for content author
  - Invalidates content-related caches (Post/Reel verification_status and processing_status changes)

**All Recommendations Implemented:**
1. ✅ **Status Endpoints** (`/status`): Caching (15s TTL), rate limiting, cache invalidation patterns, query optimization
2. ✅ **My-Reports Endpoint** (`/my-reports`): Caching (60s TTL, per-user, per-page), rate limiting, cache invalidation patterns, query optimization
3. ✅ **Approve Endpoints** (`/approve`): Rate limiting added, cache invalidation working correctly

---

### 📊 Analytics Endpoints (`/api/analytics`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/analytics/user/<user_id>` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_ANALYTICS` | `app/routes/analytics.py:16` | ✅ Yes | ✅ Yes | Decorator | Invalidates user analytics cache when user's posts/reels are created/deleted, liked/commented on, verification_status changes, or followers_count changes | ❌ No |
| `/api/analytics/user/<user_id>/growth` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_ANALYTICS` | `app/routes/analytics.py:148` | ✅ Yes | ✅ Yes | Decorator | Invalidates growth analytics cache when user's posts/reels are created/deleted (affects daily content counts) | ❌ No |
| `/api/analytics/platform` | GET | **Public** | ✅ Yes | `RATELIMIT_ANALYTICS` | `app/routes/analytics.py:225` | ✅ Yes | ✅ Yes | Decorator | Invalidates platform cache when posts/reels are created/deleted, likes/comments change, fact-checks complete, or user counts change | ❌ No |
| `/api/analytics/trending` | GET | **Public** | ✅ Yes | `RATELIMIT_ANALYTICS` | `app/routes/analytics.py:287` | ✅ Yes | ✅ Yes | Decorator | Invalidates trending cache when posts/reels are created/deleted, liked/unliked, commented on, or verification_status changes (affects engagement scores) | ❌ No |
| `/api/analytics/fact-check-stats` | GET | **Public** | ✅ Yes | `RATELIMIT_ANALYTICS` | `app/routes/analytics.py:385` | ✅ Yes | ✅ Yes | Decorator | Invalidates fact-check stats cache when FactCheck records are created/updated/deleted or verification_status changes | ❌ No |

**Details:**
- Analytics: `30 per minute` (Production), `200 per minute` (Development)
- User Analytics: `30 per minute` (Production), `200 per minute` (Development) - User-specific data, requires authentication
- Platform Analytics: `30 per minute` (Production), `200 per minute` (Development) - Public endpoint for landing page
- **Note:** 3 endpoints (platform, trending, fact-check-stats) remain public to power the unauthenticated landing page but are protected by rate limiting and 60s caching.

**User Analytics Endpoint (`GET /api/analytics/user/<user_id>`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-query (60s TTL) using Flask-Caching decorator
- **Cache Key:** `analytics:user:{user_id}:{days}` (auto-generated with query_string=True)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns comprehensive analytics for a specific user (content stats, engagement metrics, verification stats, audience stats, top performing content)
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - User's posts/reels are created/deleted (affects content counts, engagement metrics, verification stats)
  - User's content gets likes/comments (affects engagement metrics)
  - User's content verification_status changes (affects verification stats)
  - User follows/unfollows (affects followers_count used in engagement rate calculations)
- **Rate Limiting:** ✅ Yes - `RATELIMIT_ANALYTICS` (30/minute production, 200/minute development)
- **Security:** Users can only view their own analytics (authorization check enforced)

**User Growth Analytics Endpoint (`GET /api/analytics/user/<user_id>/growth`) Caching Strategy:**
- **Backend Cache:** Cached per-user, per-query (60s TTL) using Flask-Caching decorator
- **Cache Key:** `analytics:growth:{user_id}:{days}` (auto-generated with query_string=True)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix function
- **Purpose:** Returns growth analytics over time (daily breakdown of posts/reels created)
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - User's posts/reels are created/deleted (affects daily content counts)
- **Rate Limiting:** ✅ Yes - `RATELIMIT_ANALYTICS` (30/minute production, 200/minute development)
- **Security:** Users can only view their own growth analytics (authorization check enforced)

**Platform Analytics Endpoint (`GET /api/analytics/platform`) Caching Strategy:**
- **Backend Cache:** Cached for 60 seconds (TTL) using Flask-Caching decorator
- **Cache Key:** `analytics:platform` (public endpoint, same for all viewers)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix
- **Purpose:** Returns overall platform statistics (total users, posts, reels, fact-checks, verification stats, recent 24h activity) for landing page marketing
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Posts/reels are created/deleted (total counts change)
  - Likes/comments change (engagement affects platform stats)
  - Fact-checks complete (fact-check count changes)
  - User counts change (new registrations)

**Trending Content Endpoint (`GET /api/analytics/trending`) Caching Strategy:**
- **Backend Cache:** Cached for 60 seconds (TTL) using Flask-Caching decorator with query string support
- **Cache Key:** `analytics:trending:{type}:{limit}` (auto-generated with query_string=True)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix and query_string=True
- **Purpose:** Returns trending content based on engagement (likes_count + comments_count) sorted by engagement score - Public endpoint for landing page
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - Posts/reels are created/deleted (affects trending list)
  - Posts/reels are liked/unliked (affects engagement score)
  - Comments are added/deleted (affects engagement score)
  - Post/reel verification_status changes (affects which content appears)

**Fact-Check Stats Endpoint (`GET /api/analytics/fact-check-stats`) Caching Strategy:**
- **Backend Cache:** Cached for 60 seconds (TTL) using Flask-Caching decorator with query string support
- **Cache Key:** `analytics:fact_check:{days}` (auto-generated with query_string=True)
- **Approach:** Flask-Caching decorator (`@cache.cached()`) with custom key prefix and query_string=True
- **Purpose:** Returns detailed fact-checking statistics (total fact-checks, claims, status distribution, accuracy rate) - Public endpoint for landing page
- **Cache Invalidation:** ✅ Yes - Automatically invalidated when:
  - FactCheck records are created/updated/deleted (affects fact-check counts and status distribution)
  - Post/reel verification_status changes (affects accuracy calculations)

**Cache Invalidation:**
- ✅ `POST /api/posts/`: Uses `invalidate_cache(model='Post', operation='create', instance=post)` - Automatically invalidates:
  - Platform analytics cache (`analytics:platform*`) - Total posts count increases
  - Trending cache (`analytics:trending*`) - New content may appear in trending
  - Author's user analytics cache (`*analytics:user:{author_id}*`) - Content counts, engagement metrics, verification stats change
  - Author's growth analytics cache (`*analytics:growth:{author_id}*`) - Daily content counts change
- ✅ `DELETE /api/posts/<post_id>`: Uses `invalidate_cache(model='Post', operation='delete', instance=post)` - Automatically invalidates:
  - Platform analytics cache - Total posts count decreases
  - Trending cache - Post removed from trending list
  - Author's user analytics cache - Content counts, engagement metrics, verification stats change
  - Author's growth analytics cache - Daily content counts change
- ✅ `POST /api/reels/`: Uses `invalidate_cache(model='Reel', operation='create', instance=reel)` - Automatically invalidates:
  - Platform analytics cache (`analytics:platform*`) - Total reels count increases
  - Trending cache (`analytics:trending*`) - New content may appear in trending
  - Author's user analytics cache (`*analytics:user:{author_id}*`) - Content counts, engagement metrics, verification stats change
  - Author's growth analytics cache (`*analytics:growth:{author_id}*`) - Daily content counts change
- ✅ `DELETE /api/reels/<reel_id>`: Uses `invalidate_cache(model='Reel', operation='delete', instance=reel)` - Automatically invalidates:
  - Platform analytics cache - Total reels count decreases
  - Trending cache - Reel removed from trending list
  - Author's user analytics cache - Content counts, engagement metrics, verification stats change
  - Author's growth analytics cache - Daily content counts change
- ✅ `POST /api/posts/<post_id>/like` or `POST /api/reels/<reel_id>/like`: Uses `invalidate_cache(model='Like', operation='create', instance=like)` - Automatically invalidates:
  - Platform analytics cache - Engagement metrics change
  - Trending cache - Engagement score changes, affects trending ranking
  - Content author's user analytics cache - Engagement metrics change
- ✅ `POST /api/posts/<post_id>/unlike` or `POST /api/reels/<reel_id>/unlike`: Uses `invalidate_cache(model='Like', operation='delete', instance=like)` - Automatically invalidates:
  - Platform analytics cache - Engagement metrics change
  - Trending cache - Engagement score changes, affects trending ranking
  - Content author's user analytics cache - Engagement metrics change
- ✅ `POST /api/posts/<post_id>/comments` or `POST /api/reels/<reel_id>/comments`: Uses `invalidate_cache(model='Comment', operation='create', instance=comment)` - Automatically invalidates:
  - Platform analytics cache - Comment counts change
  - Trending cache - Engagement score changes (comments_count affects ranking)
  - Content author's user analytics cache - Engagement metrics change
- ✅ `DELETE /api/posts/comments/<comment_id>` or `DELETE /api/reels/comments/<comment_id>`: Uses `invalidate_cache(model='Comment', operation='delete', instance=comment)` - Automatically invalidates:
  - Platform analytics cache - Comment counts change
  - Trending cache - Engagement score changes
  - Content author's user analytics cache - Engagement metrics change
- ✅ `POST /api/fact-check/post/<post_id>` or `POST /api/fact-check/reel/<reel_id>`: Background Celery tasks use explicit cache invalidation after FactCheck creation/update - Automatically invalidates:
  - Platform analytics cache - Fact-check count changes
  - Fact-check stats cache (`analytics:fact_check*`) - Status distribution and accuracy rate change
  - Content author's user analytics cache - Verification stats change when verification_status updates
- ✅ `POST /api/social/follow/<username>` or `POST /api/social/unfollow/<username>`: Uses `invalidate_cache(model='User', operation='update', ...)` with `changed_fields=['followers_count', 'following_count']` - Automatically invalidates:
  - Platform analytics cache - User counts may change (if tracking active users)
  - Follower's user analytics cache - Followers_count changes affect engagement rate calculations
  - Followed user's user analytics cache - Followers_count changes affect engagement rate calculations

---

### 📤 Upload Endpoints (`/api/uploads`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Cache | Cache Invalidation | Approach | Invalidation Reason | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|-------|-------------------|----------|-------------------|----------------|
| `/api/uploads/pre-process` | POST | **Secured** (JWT) | ✅ Yes | `RATELIMIT_PRE_PROCESS` | `app/routes/uploads.py:32` | ❌ No | ❌ No | - | Write operation - triggers background task | ❌ No |
| `/api/uploads/pre-process/stream/<task_id>` | GET | **Secured** (JWT via query) | ✅ Yes | `RATELIMIT_STATUS_CHECK` | `app/routes/uploads.py:135` | ❌ No | ❌ No | - | SSE stream - real-time data, no caching needed | ❌ No |

**Details:**
- Pre-Process: `30 per hour` (Production), `200 per hour` (Development)
- Stream Status Check: `60 per hour` (Production), `500 per hour` (Development)
- SSE stream uses JWT authentication via query parameter (`?token=...`)

**Endpoint Analysis:**

**1. `/api/uploads/pre-process` (POST) - Start Background Pre-Processing**
- **Purpose:** Background pre-processing for file uploads. Starts content extraction (OCR, speech-to-text, etc.) immediately after file selection, BEFORE user submits the post/reel. Returns `processing_token` to link with final post/reel creation.
- **Caching:** ❌ No - Write operation that triggers background Celery task
- **Rate Limiting:** ✅ Yes - `RATELIMIT_PRE_PROCESS` (30/hour production, 200/hour development)
- **Cache Invalidation:** ❌ No - Does not modify any cached data
- **Security Features:**
  - File type validation (magic bytes check, not just extension)
  - File size validation (configurable limits via `MAX_IMAGE_UPLOAD_MB`, `MAX_VIDEO_UPLOAD_MB`)
  - Secure filename handling
  - Allowed extensions validation (via `ALLOWED_IMAGE_EXTENSIONS`, `ALLOWED_VIDEO_EXTENSIONS`)
- **Process Flow:**
  1. Validate file type, extension, and size
  2. Generate unique `processing_token` (UUID)
  3. Save file to temp folder
  4. Dispatch `pre_extract_content_task` to Celery
  5. Return `processing_token` and `task_id` to client
- **Anonymous Mode:** ❌ No - Requires authentication
- **Status:** ✅ Complete

**2. `/api/uploads/pre-process/stream/<task_id>` (GET) - SSE Stream for Pre-Processing Status**
- **Purpose:** Real-time Server-Sent Events (SSE) stream of pre-processing task status. Client polls this endpoint to get live updates on background extraction progress.
- **Caching:** ❌ No - SSE stream provides real-time data, caching would defeat the purpose
- **Rate Limiting:** ✅ Yes - `RATELIMIT_STATUS_CHECK` (60/hour production, 500/hour development)
- **Cache Invalidation:** ❌ No - Read-only stream, does not modify data
- **Authentication:** JWT via query parameter (`?token=...`) or headers
- **SSE States Supported:**
  - `PENDING`: Task waiting to start (0% progress)
  - `STARTED`: Task running (5% progress)
  - `PROGRESS`: Task in progress (custom % progress)
  - `SUCCESS`: Task completed (100% progress, includes result)
  - `FAILURE`: Task failed (error message)
- **Stream Behavior:**
  - Polls Celery task status every 0.5 seconds
  - Auto-closes stream when task reaches terminal state (SUCCESS/FAILURE/REVOKED)
  - Handles client disconnections gracefully
  - Disables response buffering for real-time updates (`X-Accel-Buffering: no`, `direct_passthrough=True`)
- **Anonymous Mode:** ❌ No - Requires authentication
- **Status:** ✅ Complete

---

### 🔔 Notification Endpoints (`/api/notifications`)

| Endpoint | Method | Public/Secured | Rate Limit | Rate Limit Config | Applied By | Anonymous Mode |
|----------|--------|----------------|------------|-------------------|------------|----------------|
| `/api/notifications` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_NOTIFICATIONS` | `app/routes/notifications.py:15` | ❌ No |
| `/api/notifications/unread-count` | GET | **Secured** (JWT) | ✅ Yes | `RATELIMIT_NOTIFICATIONS` | `app/routes/notifications.py:45` | ❌ No |
| `/api/notifications/<notification_id>/read` | PUT | **Secured** (JWT) | ✅ Yes | `RATELIMIT_NOTIFICATION_MUTATIONS` | `app/routes/notifications.py:16` | ❌ No |
| `/api/notifications/mark-all-read` | PUT | **Secured** (JWT) | ✅ Yes | `RATELIMIT_NOTIFICATION_MUTATIONS` | `app/routes/notifications.py:45` | ❌ No |
| `/api/notifications/<notification_id>` | DELETE | **Secured** (JWT) | ✅ Yes | `RATELIMIT_NOTIFICATION_MUTATIONS` | `app/routes/notifications.py:93` | ❌ No |
| `/api/notifications/stream` | GET | **Secured** (JWT via query) | ✅ Yes | `RATELIMIT_NOTIFICATION_STREAM` | `app/routes/notifications.py:112` | ❌ No |

**Details:**
- Notification feed (GET / unread-count): `120 per hour` (Production), `500 per hour` (Development)
- Notification mutations (mark read / mark all / delete): `60 per hour` (Production), `300 per hour` (Development)
- SSE stream: `10 per minute` (Production), `60 per minute` (Development) and uses JWT via query parameter (`?token=...`)

---

## 📊 Summary Statistics

### Security Coverage
- **Total Endpoints:** 58
- **Public Endpoints:** 3 (5%) - Only analytics endpoints for landing page marketing
- **Secured Endpoints:** 55 (95%) - All internal data requires authentication
- **Endpoints with Rate Limiting:** 27 (47%) - Increased from 23 with fact-check optimizations
- **Endpoints with Caching:** 8 (14%) - Increased from 5 with fact-check optimizations

### Rate Limiting Coverage
- ✅ **Well Protected:** Authentication, Content Creation, Fact-Checking, Analytics
- ⚠️ **Partially Protected:** Social actions (follow/unfollow), User lookups
- ❌ **Not Protected:** Most read endpoints (GET posts, reels, comments), Like/Unlike, Comment creation

### Caching Coverage
- ✅ **Cached:** 3 analytics endpoints (platform, trending, fact-check-stats) with 60s TTL - Public endpoints for landing page
- ✅ **Cached:** User profile endpoint (`GET /api/users/<username>`) with 300s TTL for authenticated users (per-user personalized cache)
- ✅ **Cached:** Auth Me endpoint (`GET /api/auth/me`) with 60s TTL
- ✅ **Cached:** Password Requirements endpoint (`GET /api/auth/password-requirements`) with 3600s TTL
- ✅ **Cached:** Fact-check status endpoints (`GET /api/fact-check/post/<post_id>/status`, `/reel/<reel_id>/status`) with 15s TTL
- ✅ **Cached:** Fact-check reports endpoint (`GET /api/fact-check/my-reports`) with 60s TTL (per-user, per-page)
- ✅ **Cache Invalidation:** Analytics caches cleared automatically after post/reel mutations, likes/unlikes, comments, and fact-check completion
- ✅ **Cache Invalidation:** User profile cache invalidated when posts/reels are created/deleted, profile is updated, follow/unfollow actions occur, or fact-check cancels content
- ✅ **Cache Invalidation:** Fact-check status caches invalidated when FactCheck records are created/updated or verification_status changes
- ✅ **Cache Invalidation:** Fact-check reports cache invalidated when FactCheck records are created/updated/deleted for user's content

---

## 🔍 Key Findings & Recommendations

### 1. Rate Limiting Gaps
**Issue:** Many endpoints lack rate limiting, especially:
- Comment creation/editing
- Like/Unlike actions
- User search
- Public content retrieval (GET posts/reels)

**Recommendation:** Add rate limiting to prevent abuse:
- Comment actions: `RATELIMIT_COMMENT_ACTIONS = '100 per hour'`
- Like actions: `RATELIMIT_LIKE_ACTIONS = '200 per hour'`
- Search: `RATELIMIT_SEARCH = '60 per hour'`

### 2. Cache Invalidation
**Status:** ✅ **Fully Implemented with Centralized System**

**Cache Invalidation Architecture:**
- **Centralized System:** `invalidate_cache()` in `app/services/cache_invalidation_service.py`
  - Smart registry automatically determines affected caches based on model changes
  - Uses Redis pattern matching to clear all query string variations
  - Supports field-level dependencies and dynamic patterns
  - Single function handles all cache invalidation across the application

**Cache Registry Mappings:**
- **Analytics Caches** (`analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`):
  - Affected by: Post, Reel, Like, Comment, FactCheck model changes
  - Also affected by: User.followers_count, User.following_count changes
  
- **User Profile Cache** (`user_profile:{username}:*`):
  - Affected by: User model changes (any field)
  - Affected by: Post/Reel creation/deletion (affects posts_count)
  - Affected by: Follow/unfollow actions (affects followers_count, following_count)

**All CRUD Operations Use Centralized Invalidation:**
- ✅ Post create/delete → Automatically invalidates analytics + author's profile
- ✅ Reel create/delete → Automatically invalidates analytics + author's profile
- ✅ Like create/delete → Automatically invalidates analytics
- ✅ Comment create/delete → Automatically invalidates analytics
- ✅ FactCheck create/update → Automatically invalidates analytics
- ✅ User profile update → Automatically invalidates user's profile cache
- ✅ Follow/unfollow → Automatically invalidates both users' profile caches
- ✅ Profile picture upload/delete → Automatically invalidates user's profile cache
- ✅ Fact-check approval/cancellation → Automatically invalidates analytics + profile cache

**Benefits:**
- ✅ No manual cache invalidation calls needed
- ✅ Consistent behavior across all CRUD operations
- ✅ Easy to extend for new APIs
- ✅ Automatic dependency resolution

### 3. SSE Authentication
**Status:** ✅ **Well Implemented**
- All SSE streams require JWT via query parameter
- Rate limited appropriately
- Proper error handling

### 4. Single Source of Truth
**Status:** ✅ **Well Implemented**
- All rate limits defined in `config.py`
- `get_rate_limit()` function provides consistent access
- Environment-specific overrides in `DevelopmentConfig`

---

## 🔄 Cache Invalidation Architecture

### Overview
The application uses a **centralized, smart cache invalidation system** that automatically determines which caches should be invalidated based on database changes.

**Location:** `app/services/cache_invalidation_service.py`

### Key Features

✅ **Automatic Dependency Detection**: The system knows which caches are affected by which database changes  
✅ **Generic & Extensible**: Easy to add new APIs and cache patterns  
✅ **Field-Level Granularity**: Can invalidate based on specific field changes  
✅ **Entity-Specific Patterns**: Supports dynamic cache patterns based on instance data  
✅ **Consistent Behavior**: All CRUD operations use the same invalidation mechanism  

### How It Works

1. **Cache Registry**: Maps database models to cache key patterns
   - Model-level dependencies (e.g., Post changes → analytics caches)
   - Field-level dependencies (e.g., User.followers_count → analytics caches)
   - Dynamic patterns (e.g., user-specific caches based on username)

2. **Centralized Invalidation**: Single function `invalidate_cache()` handles all cache invalidation
   ```python
   invalidate_cache(model='Post', operation='delete', instance=post)
   # Automatically invalidates:
   #   - Analytics caches (platform, trending, fact_check)
   #   - User profile cache (author's profile)
   ```

3. **Pattern Matching**: Uses Redis `SCAN` to find and clear all matching cache keys
   - Supports wildcards (`*`)
   - Handles query string variations automatically
   - Efficient for large cache datasets

### Current Cache Mappings

#### Analytics Caches
- **Patterns**: `analytics:platform*`, `analytics:trending*`, `analytics:fact_check*`
- **Affected By**: 
  - Post, Reel, Like, Comment, FactCheck model changes
  - User.followers_count, User.following_count changes

#### User Profile Caches
- **Pattern**: `user_profile:{username}:*`
- **Affected By**:
  - User model changes (any field)
  - Post/Reel creation/deletion (affects posts_count)
  - Follow/unfollow actions (affects followers_count, following_count)

#### User Posts Caches
- **Pattern**: `user_posts:{username}:*` (decorator-based cache with query_string=True)
- **Affected By**:
  - Post creation/deletion (new content added/removed from user's posts list)

#### User Reels Caches
- **Pattern**: `user_reels:{username}:*` (decorator-based cache with query_string=True)
- **Affected By**:
  - Reel creation/deletion (new content added/removed from user's reels list)

#### Auth Me Caches
- **Pattern**: `auth:me:{user_id}*`
- **Affected By**: 
  - User model changes (any field) - profile updates, picture changes
  - Automatically invalidated when user profile is updated via `/api/users/profile`

#### Posts Feed Caches
- **Pattern**: `posts_feed:*` (decorator-based cache with query_string=True)
- **Affected By**:
  - Post creation/deletion (new/removed content in feed)
  - Post like/unlike (`is_liked` status changes)
  - Post verification_status changes (pending → verified)
  - Comment create/delete (engagement changes)

#### Single Post Caches
- **Pattern**: `*view:app.routes.posts.get_post*` (decorator-based cache per-user, per-post)
- **Affected By**:
  - Post update/delete (post data changes or removed)
  - Post like/unlike (`is_liked` status changes)
  - Comment create/delete (affects `comments_count`)
  - Post verification_status changes

#### Post Comments Caches
- **Pattern**: `*view:app.routes.posts.get_comments*` (decorator-based cache per-user, per-post, per-page)
- **Affected By**:
  - Comment create/delete (new/removed comments in list)

#### Reels Feed Caches
- **Pattern**: `reels_feed:*` (decorator-based cache with query_string=True)
- **Affected By**:
  - Reel creation/deletion (new/removed content in feed)
  - Reel like/unlike (`is_liked` status changes)
  - Reel verification_status changes (pending → verified)
  - Comment create/delete (engagement changes)

#### Single Reel Caches
- **Pattern**: `*view:app.routes.reels.get_reel*` (decorator-based cache per-user, per-reel)
- **Affected By**:
  - Reel update/delete (reel data changes or removed)
  - Reel like/unlike (`is_liked` status changes)
  - Comment create/delete (affects `comments_count`)
  - Reel verification_status changes

#### Reel Comments Caches
- **Pattern**: `*view:app.routes.reels.get_comments*` (decorator-based cache per-user, per-reel, per-page)
- **Affected By**:
  - Comment create/delete (new/removed comments in list)

#### Social Followers Caches
- **Pattern**: `social_followers:{username}:*` (decorator-based cache per-username, per-page)
- **Affected By**:
  - User.followers_count field changes (follow/unfollow actions)

#### Social Following Caches
- **Pattern**: `social_following:{username}:*` (decorator-based cache per-username, per-page)
- **Affected By**:
  - User.following_count field changes (follow/unfollow actions)

#### Social Feed Caches
- **Pattern**: `social_feed:*` (decorator-based cache per-user, per-page)
- **Affected By**:
  - Post/Reel creation/deletion (new/removed content from followed users)
  - Post/Reel like/unlike (`is_liked` status changes)
  - Post/Reel verification_status changes (pending → verified)
  - Comment create/delete (engagement changes)
  - User.following_count field changes (follow/unfollow actions - invalidates specific user's feed)

#### Social Explore Caches
- **Pattern**: `social_explore:*` (decorator-based cache per-user, per-page)
- **Affected By**:
  - Post/Reel creation/deletion (affects trending list)
  - Post/Reel like/unlike (affects engagement score AND `is_liked` status)
  - Post/Reel verification_status changes (affects which content appears)
  - Comment create/delete (affects engagement score)

#### Fact-Check Status Caches
- **Pattern**: `*view:app.routes.fact_check.get_post_fact_check_status*`, `*view:app.routes.fact_check.get_reel_fact_check_status*` (decorator-based cache, not personalized)
- **Affected By**:
  - FactCheck model create/update (fact-check status changes)
  - Post/Reel verification_status field changes (affects verification status display)

#### Fact-Check Reports Caches
- **Pattern**: `fact_check_reports:{user_id}:*` (decorator-based cache per-user, per-page)
- **Affected By**:
  - FactCheck model create/update/delete (new/updated fact-checks for user's content)
  - Post/Reel verification_status field changes (affects verification status in reports)

#### User Analytics Caches
- **Pattern**: `*analytics:user:{user_id}*` (decorator-based cache per-user, per-query)
- **Affected By**:
  - User's posts/reels create/delete (affects content counts, engagement metrics, verification stats)
  - User's content gets likes/comments (affects engagement metrics)
  - User's content verification_status changes (affects verification stats)
  - User.followers_count field changes (affects engagement rate calculations)

#### User Growth Analytics Caches
- **Pattern**: `*analytics:growth:{user_id}*` (decorator-based cache per-user, per-query)
- **Affected By**:
  - User's posts/reels create/delete (affects daily content counts)

### Cache Invalidation Flow

```
User Action (e.g., Delete Post)
    ↓
Database Update (posts_count decremented)
    ↓
invalidate_cache(model='Post', operation='delete', instance=post)
    ↓
Cache Registry looks up patterns for 'Post' model
    ↓
Automatically invalidates:
  - analytics:platform*
  - analytics:trending*
  - analytics:fact_check*
  - user_profile:{author_username}:*
    ↓
Next Request → Fresh data from database
```

### Browser Cache Strategy (Profile Endpoint)

**Issue Fixed:** Browser was caching profile responses even after `posts_count` changed, causing stale data in UI.

**Solution Implemented:**
1. **ETag includes `posts_count`:** ETag hash now includes `user_id:updated_at:is_following:posts_count`
   - When `posts_count` changes, ETag changes
   - Browser sees new ETag and fetches fresh data

2. **Conditional Cache-Control headers:**
   - **Own profile (authenticated):** `Cache-Control: no-cache, must-revalidate`
     - Always fetches fresh data from backend
     - No browser caching to prevent stale `posts_count`
   - **Other profiles:** `Cache-Control: public, max-age=300`
     - 5-minute browser cache with ETag validation
     - Browser revalidates if ETag changes

3. **Backend cache skip for own profile:**
   - Authenticated users viewing their own profile bypass backend cache
   - Ensures fresh data is always served

### Adding New Caches

To add a new cached API endpoint:

1. **Add cache decorator to endpoint:**
   ```python
   @cache.cached(timeout=300, key_prefix='my_new_cache')
   def my_endpoint():
       ...
   ```

2. **Register in cache registry** (`app/services/cache_invalidation_service.py`):
   ```python
   # In CacheRegistry._initialize_registry()
   self.register('ModelName', ['my_new_cache:*'])
   ```

3. **Done!** Cache is automatically invalidated when the model changes.

**Implementation Details:**
- All cache invalidations use the centralized `invalidate_cache()` function from `app/services/cache_invalidation_service.py`
- The system uses a smart registry that maps database models to cache key patterns
- Redis pattern matching ensures all query string variations are cleared
- Field-level dependencies allow granular invalidation (e.g., User.followers_count changes)

---

## 📝 Notes

1. **Flask-Limiter vs APIRateLimiter:**
   - Flask-Limiter: HTTP endpoint rate limiting (IP-based)
   - APIRateLimiter: Gemini API rate limiting (per-model, token-based)

2. **Cache Strategy:**
   - **Analytics endpoints:** 60-second TTL, invalidated on all content mutations (Public endpoints for landing page)
   - **User profile endpoint (`GET /api/users/<username>`):**
     - Backend cache: 300s TTL for authenticated users (per-user personalized cache)
     - Browser cache: Disabled for own profile (`Cache-Control: no-cache`), 5min for others
     - ETag includes `posts_count` to ensure browser cache invalidates when count changes
     - Cache key: `user_profile:{username}:{user_id}` (per-user cache for personalized `is_following` status)
   - **Auth Me endpoint (`GET /api/auth/me`):**
     - Backend cache: 60s TTL (manual caching approach)
     - Cache key: `auth:me:{user_id}`
     - Automatically invalidated when User model updates
   - **Password Requirements endpoint (`GET /api/auth/password-requirements`):**
     - Backend cache: 3600s TTL (1 hour, decorator approach)
     - Cache key: `auth:password_requirements`
     - Static configuration data, no invalidation needed
   - **No cache for dynamic content:** Posts/reels/comments responses remain uncached

3. **Cache Invalidation:**
   - **Centralized System:** Single `invalidate_cache()` function handles all cache invalidation
   - **Location:** `app/services/cache_invalidation_service.py`
   - **Smart Registry:** Automatically determines affected caches based on model changes
   - **Pattern-based deletion:** Uses Redis `SCAN` to clear all query string variations
   - **Comprehensive coverage:** All CRUD operations trigger appropriate cache invalidation
   - **Background tasks:** Celery tasks use centralized system after fact-check completion
   - **Extensible:** Easy to add new caches by registering patterns in the cache registry

4. **Development vs Production:**
   - Development config (`DevelopmentConfig`) overrides base rate limits with higher values (typically 5-10x) for testing
   - Some rate limits (e.g., comment operations, like actions, posts feed) use base values in development
   - Production uses base Config values with stricter limits for security
   - See "Development Config Overrides" section above for complete list of overridden limits

5. **JWT Authentication:**
   - Standard endpoints: JWT in `Authorization: Bearer <token>` header
   - SSE streams: JWT in query parameter (`?token=<token>`)

6. **Browser Cache Fix (Profile Endpoint):**
   - **Problem:** `posts_count` not updating in UI after deletion (browser cache issue)
   - **Root Cause:** ETag didn't include `posts_count`, browser cached response for 5 minutes
   - **Solution:** 
     - Added `posts_count` to ETag calculation
     - Disabled browser cache for own profile (`Cache-Control: no-cache`)
     - Improved cache logic to skip backend cache for own profile
   - **Result:** Profile data always fresh, especially `posts_count`

7. **Security Fix (Critical - December 2024):**
   - **Issue:** Unauthorized users (no account) had access to all internal data endpoints
   - **Problem:** Endpoints were using `verify_jwt_in_request(optional=True)`, allowing unauthenticated access
   - **Impact:** 
     - User profiles, posts, reels, comments accessible without login
     - Privacy violation - internal data exposed to unauthorized users
     - Potential for data scraping and abuse
   - **Solution:**
     - Changed all internal data endpoints to require `@jwt_required()` decorator
     - Removed optional JWT verification from user, post, reel, social, and fact-check endpoints
     - Only 3 analytics endpoints remain public (for landing page marketing)
   - **Endpoints Secured:**
     - User endpoints: `/api/users/<username>`, `/api/users/<username>/posts`, `/api/users/<username>/reels`, `/api/users/search`
     - Post endpoints: `GET /api/posts/`, `GET /api/posts/<post_id>`, `GET /api/posts/<post_id>/comments`
     - Reel endpoints: `GET /api/reels/`, `GET /api/reels/<reel_id>`, `GET /api/reels/<reel_id>/comments`
     - Social endpoints: `GET /api/social/followers/<username>`, `GET /api/social/following/<username>`, `GET /api/social/explore`
     - Fact-check endpoints: `GET /api/fact-check/post/<post_id>/status`, `GET /api/fact-check/reel/<reel_id>/status`
   - **Result:** All internal data now requires authentication. Only public endpoints are 3 analytics APIs for landing page.

