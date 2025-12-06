# Flask Backend Architecture Analysis & Optimization Recommendations

**Analysis Date:** 2024  
**Project:** DEMN Backend (Flask + Celery + Redis + PostgreSQL)

---

## TABLE OF CONTENTS

1. [Architecture Overview](#architecture-overview)
2. [Project Structure](#project-structure)
3. [Database Layer Analysis](#database-layer-analysis)
4. [Redis Infrastructure](#redis-infrastructure)
5. [Celery Task System](#celery-task-system)
6. [Caching Layer](#caching-layer)
7. [SSE Endpoints](#sse-endpoints)
8. [JWT Authentication](#jwt-authentication)
9. [Gemini API Integration](#gemini-api-integration)
10. [Semantic Search](#semantic-search)
11. [Issues & Recommendations](#issues--recommendations)
12. [Architecture Diagram](#architecture-diagram)

---

## ARCHITECTURE OVERVIEW

### Entry Points
- **WSGI Entry:** `run.py` → `app/__init__.py::create_app()`
- **Celery Entry:** `celery_app.py` → `make_celery()`
- **Config Loading:** `config.py` (reads from `.env` via `python-dotenv`)

### Application Factory Pattern
✅ **Well Implemented:** `create_app()` factory with config-based initialization

### Environment Management
- Uses `python-dotenv` for `.env` loading
- Config classes: `Config` (base), `DevelopmentConfig`, `ProductionConfig`
- ✅ **Good:** Production config validates SECRET_KEY and CORS_ORIGINS

---

## PROJECT STRUCTURE

```
backend/
├── app/
│   ├── __init__.py              # App factory, extensions init
│   ├── models.py                 # SQLAlchemy models (7 models)
│   ├── routes/                    # 8 blueprints
│   │   ├── auth.py
│   │   ├── posts.py
│   │   ├── reels.py
│   │   ├── notifications.py      # SSE endpoint
│   │   ├── fact_check.py
│   │   ├── analytics.py
│   │   ├── social.py
│   │   └── users.py
│   ├── services/                  # Business logic layer
│   │   ├── gemini/                # Modular Gemini services
│   │   ├── cache_invalidation_service.py
│   │   ├── embedding_service.py
│   │   ├── ai_search_service.py
│   │   ├── notification_service.py
│   │   └── processing_status_service.py
│   ├── celery_tasks/              # Background tasks
│   │   ├── base.py                # DatabaseTask, TaskLock
│   │   ├── fact_check_post.py
│   │   ├── fact_check_reel.py
│   │   ├── generate_embedding.py
│   │   └── cleanup_*.py
│   ├── middleware/
│   │   ├── security.py            # Input validation, headers
│   │   └── logging_config.py      # Request ID tracking
│   └── utils/
│       ├── cache_keys.py
│       ├── jwt_helper.py
│       └── processing_token.py
├── celery_app.py                  # Celery configuration
├── config.py                      # Configuration management
└── run.py                         # WSGI entry point
```

### Blueprints Registered
- `/api/auth` - Authentication
- `/api/users` - User management
- `/api/posts` - Post CRUD
- `/api/reels` - Reel CRUD
- `/api/social` - Follow/unfollow, feeds
- `/api/fact-check` - Fact-checking endpoints
- `/api/analytics` - Analytics
- `/api/uploads` - File uploads
- `/api/notifications` - Notifications + SSE stream

---

## DATABASE LAYER ANALYSIS

### Database: Neon PostgreSQL
- **Connection Pooling:** ✅ Configured
  - `pool_size: 20`
  - `max_overflow: 10`
  - `pool_pre_ping: True`
  - `pool_recycle: 300s`
- **ORM:** SQLAlchemy 2.0.36 (Flask-SQLAlchemy 3.1.1)

### Schema Analysis

#### Tables & Relationships

1. **users**
   - Indexes: `username`, `email`, `created_at`, `full_name`
   - Denormalized counters: `followers_count`, `following_count`, `posts_count`
   - Relationships: `posts`, `reels`, `comments`, `likes`, `followed` (many-to-many)

2. **posts**
   - Indexes: `(user_id, created_at)`, `verification_status`, `processing_status`
   - Embedding fields: `embedding` (JSON text), `embedding_model`, `embedding_task_type`
   - Relationships: `comments`, `likes`, `fact_checks`

3. **reels**
   - Similar structure to posts
   - Indexes: `(user_id, created_at)`, `verification_status`, `processing_status`
   - Embedding fields: same as posts

4. **comments**
   - Indexes: `(post_id, created_at)`, `(reel_id, created_at)`, `user_id`
   - Supports both posts and reels

5. **likes**
   - Unique constraints: `(user_id, post_id)`, `(user_id, reel_id)`
   - Indexes: `(post_id, created_at)`, `(reel_id, created_at)`

6. **fact_checks**
   - Indexes: `post_id`, `reel_id`, `status`, `created_at`
   - JSON fields: `claims_detected`, `verification_results`, `sources`, `edit_suggestions`

7. **notifications**
   - Indexes: `(user_id, is_read)`, `(user_id, created_at)`, `type`
   - Foreign keys: `user_id`, `actor_id`, `post_id`, `reel_id`, `comment_id`

8. **followers** (association table)
   - Indexed on `created_at`

### ORM Usage Patterns

#### ✅ Good Practices
- Lazy loading with `lazy="dynamic"` for large relationships
- Cascade deletes configured (`cascade="all, delete-orphan"`)
- Indexes on foreign keys and frequently queried fields
- Composite indexes for common query patterns

#### ⚠️ Potential Issues

1. **N+1 Query Risks**
   - `Post.to_dict()` calls `self.author.to_dict()` → potential N+1
   - **Location:** `models.py:164`, `models.py:259`
   - **Mitigation:** Routes use `joinedload(Post.author)` ✅

2. **Embedding Storage**
   - Stored as JSON text (`db.Text`) instead of `pgvector` extension
   - **Impact:** Cannot use PostgreSQL vector similarity search
   - **Recommendation:** Migrate to `pgvector` for native vector operations

3. **Denormalized Counters**
   - `likes_count`, `comments_count` stored in DB
   - **Risk:** Race conditions on concurrent updates
   - **Current:** Uses SQLAlchemy `update()` with `func.greatest()` ✅

4. **Missing Indexes**
   - `fact_checks.created_at` not indexed (used in ordering)
   - **Status:** ✅ Actually indexed (`idx_factcheck_created`)

### Migration Strategy
- ❌ **No Alembic detected** - Uses `db.create_all()` in app factory
- **Risk:** No version control for schema changes
- **Recommendation:** Add Alembic migrations

### Transaction Management
- ✅ Uses Flask-SQLAlchemy session management
- ✅ Explicit commits after mutations
- ✅ Rollback on errors in cleanup functions

---

## REDIS INFRASTRUCTURE

### Redis Database Separation (4 DBs)

| DB Index | Purpose | Key Patterns | TTL Strategy |
|----------|---------|--------------|--------------|
| **DB 0** | Celery Broker & Result Backend | `celery-task-meta-*`, `celery-task-*` | `CELERY_RESULT_EXPIRES` (3600s) |
| **DB 1** | Application Cache | `india_*`, `comment_suggestions:*`, `pre_extract:*` | Varies (300s-600s) |
| **DB 2** | Processing Status (SSE Pub/Sub) | `processing:*`, `notifications:user:*` | Pub/Sub (no TTL) |
| **DB 3** | Rate Limiting | `gemini_rate_limit:*`, Flask-Limiter keys | Sliding window (60s-86400s) |

### Connection Management

#### ⚠️ **CRITICAL ISSUE: Multiple Redis Client Instances**

**Problem:** Different parts of the codebase create separate Redis clients:

1. **App-level client** (`app/__init__.py:27`)
   ```python
   redis_client = redis.from_url(app.config.get("REDIS_URL"))
   ```

2. **Processing Status Service** (`processing_status_service.py:28`)
   ```python
   redis.from_url(redis_url, decode_responses=True)  # Creates new client
   ```

3. **Notification Service** (`notification_service.py:23`)
   ```python
   redis.from_url(redis_url, decode_responses=True)  # Creates new client
   ```

4. **Cache Backend** (Flask-Caching)
   - Uses its own Redis connection pool

**Impact:**
- No connection pooling across services
- Potential connection exhaustion under load
- Inconsistent `decode_responses` settings

**Recommendation:** Use a single Redis connection pool factory

### Serialization Format
- **JSON:** Used for cache values, pub/sub messages
- **String:** Used for simple keys (task IDs, tokens)
- ✅ Consistent encoding/decoding

### Memory Usage Concerns

#### Key Patterns & TTLs

1. **Processing Tokens** (`pre_extract:*`)
   - TTL: 600s (10 minutes)
   - ✅ Cleanup task runs every 10 minutes

2. **Comment Suggestions** (`comment_suggestions:*`)
   - TTL: 300s (5 minutes)
   - ✅ Reasonable

3. **Celery Task Metadata** (`celery-task-meta-*`)
   - TTL: 3600s (1 hour)
   - ✅ Auto-expires via `CELERY_RESULT_EXPIRES`

4. **Rate Limiting Keys** (`gemini_rate_limit:*`)
   - TTL: Sliding window (60s-86400s)
   - ✅ Auto-expires

#### ⚠️ Potential Memory Leaks

1. **SSE Pub/Sub Channels**
   - No TTL on channel subscriptions
   - **Risk:** Orphaned channels if clients disconnect improperly
   - **Mitigation:** ✅ Cleanup in `finally` blocks

2. **Cache Keys Without TTL**
   - Some cache patterns may not have TTL
   - **Recommendation:** Audit all cache.set() calls

---

## CELERY TASK SYSTEM

### Task Discovery & Registration

**Tasks Defined:**
- `app.tasks.fact_check_post_task`
- `app.tasks.fact_check_reel_task`
- `app.tasks.pre_extract_content_task`
- `app.tasks.generate_content_embedding_task`
- `app.tasks.generate_comment_suggestions_task`
- `app.tasks.cleanup_old_processing_tasks`
- `app.tasks.cleanup_temp_files`
- `app.tasks.cleanup_redis_cache`

**Registration:** ✅ Via `celery_app.py::include=["app.tasks"]`

### Broker/Backend Configuration

- **Broker:** Redis DB 0 (`CELERY_BROKER_URL`)
- **Result Backend:** Redis DB 0 (`CELERY_RESULT_BACKEND`)
- **Serialization:** JSON ✅
- **Timezone:** UTC ✅

### Task Routing & Queues

**Queues:**
- `fact_checking` (default) - AI-heavy tasks
- `maintenance` - Cleanup tasks

**Routing:**
```python
celery.conf.task_routes = {
    "app.tasks.fact_check_post_task": {"queue": "fact_checking"},
    "app.tasks.fact_check_reel_task": {"queue": "fact_checking"},
    "app.tasks.cleanup_old_processing_tasks": {"queue": "maintenance"},
    # ...
}
```

✅ **Good:** Separation of heavy vs lightweight tasks

### Retry Policies

**Configured:**
- `max_retries: 3` (for fact-check tasks)
- `default_retry_delay: 60s`
- `task_time_limit: 300s` (5 min)
- `task_soft_time_limit: 240s` (4 min)

✅ **Good:** Reasonable timeouts and retries

### Task Chaining/Grouping

- ❌ **No chaining detected** - Tasks are independent
- **Recommendation:** Consider chaining for post-upload workflow:
  ```
  pre_extract → fact_check → generate_embedding
  ```

### Result Backend Usage

- ✅ `ignore_result=True` for most tasks (reduces Redis usage)
- ✅ `CELERY_RESULT_EXPIRES=3600s` prevents accumulation

### Beat Scheduler

**Periodic Tasks:**
- `cleanup-old-processing-tasks` - Every hour
- `cleanup-temp-files` - Every 10 minutes
- `cleanup-redis-cache` - Every 10 minutes

✅ **Good:** Regular maintenance prevents resource leaks

### Idempotency Guarantees

**Task Locking:**
- ✅ `TaskLock` class in `celery_tasks/base.py`
- Uses Redis `SET NX` for distributed locking
- **Usage:** Not consistently applied across all tasks

**Recommendation:** Add locking to fact-check tasks to prevent duplicate processing

---

## CACHING LAYER

### Cache Decorator Implementation

**Framework:** Flask-Caching 2.3.0
- **Backend:** Redis (DB 1)
- **Key Prefix:** `india_`
- **Default TTL:** 300s (5 minutes)

### Cache Service Architecture

**Centralized Invalidation:** ✅ `cache_invalidation_service.py`
- Registry-based pattern matching
- Model/field-level dependency tracking
- Pattern-based key invalidation

### Cache Key Generation Strategy

**Patterns:**
- `user_profile:{username}:*`
- `posts_feed:*`
- `ai_search:{username}:{query_hash}`
- `fact_check_status:post:{post_id}`

**Collision Risk:** ✅ Low - Uses namespaces and IDs

### TTL Policies

| Cache Type | TTL | Location |
|------------|-----|----------|
| Default | 300s | `config.py:112` |
| Comment Suggestions | 300s | `routes/posts.py:47` |
| Processing Tokens | 600s | `celery_tasks/pre_extract.py:194` |
| AI Search | 60s | `services/ai_search_service.py:53` |

✅ **Reasonable:** Short TTLs for dynamic content

### Cache Invalidation Triggers

**Automatic Invalidation:**
- ✅ Post create/update/delete → invalidates feeds, user posts, single post
- ✅ Reel create/update/delete → invalidates feeds, user reels, single reel
- ✅ Like/Comment → invalidates feeds, single content
- ✅ User → invalidates comment lists
- ✅ FactCheck → invalidates fact-check status

**Pattern Matching:**
- Uses Redis `SCAN` with patterns
- ✅ Efficient: Batches deletions

### Cache Stampede Prevention

- ❌ **No stampede prevention** (e.g., lock-based cache warming)
- **Risk:** Multiple requests trigger expensive operations simultaneously
- **Recommendation:** Add cache warming with distributed locks

---

## SSE ENDPOINTS

### Connection Lifecycle Management

**Endpoints:**
1. `/api/notifications/stream` - Real-time notifications
2. `/api/posts/<id>/processing-status/stream` - Post processing updates
3. `/api/reels/<id>/processing-status/stream` - Reel processing updates
4. `/api/uploads/pre-process/<task_id>/stream` - Pre-processing updates

### Client Tracking Mechanism

- ✅ Uses Redis Pub/Sub channels
- **Channels:**
  - `notifications:user:{user_id}`
  - `processing:post:{post_id}`
  - `processing:reel:{reel_id}`

### Event Broadcasting Pattern

**Publisher:** Celery tasks → Redis `PUBLISH`
**Subscriber:** Flask route → Redis `SUBSCRIBE` → SSE stream

✅ **Good:** Decoupled via Redis pub/sub

### Heartbeat/Keepalive Implementation

**Heartbeat:**
- ✅ Sends `:heartbeat\n\n` every 5 iterations (0.5s)
- **Location:** `routes/posts.py:567`

### Connection Timeout Handling

- ✅ `pubsub.get_message(timeout=0.1)` - Non-blocking
- ✅ DB polling fallback after 10 iterations (1s)
- ✅ Cleanup in `finally` blocks

### Scalability Concerns

#### ⚠️ **CRITICAL: Multi-Worker/Multi-Instance Support**

**Current Architecture:**
- Each Flask worker subscribes to Redis channels
- ✅ **Works:** Redis pub/sub is distributed

**Potential Issues:**
1. **Connection Limits:** Each worker maintains persistent connections
2. **Memory:** Pub/Sub connections consume Redis memory
3. **Load Balancing:** SSE connections should be sticky (same worker)

**Recommendation:**
- Use sticky sessions (e.g., nginx `ip_hash`)
- Monitor Redis connection count
- Consider WebSocket upgrade for better scalability

### Backpressure Handling

- ❌ **No backpressure mechanism**
- **Risk:** Slow clients can buffer messages in Redis
- **Recommendation:** Add message queue size limits

---

## JWT AUTHENTICATION

### Token Generation

**Library:** Flask-JWT-Extended 4.6.0
- **Algorithm:** HS256 (default)
- **Expiry:** 24 hours (`JWT_ACCESS_TOKEN_EXPIRES`)
- **Claims:** User ID (`sub`)

### Token Validation Middleware

- ✅ `@jwt_required()` decorator on protected routes
- ✅ Error handlers: `invalid_token_loader`, `expired_token_loader`, `revoked_token_loader`

### Refresh Token Strategy

- ❌ **No refresh tokens** - Only access tokens
- **Impact:** Users must re-login after 24 hours
- **Recommendation:** Add refresh token flow

### Token Revocation Mechanism

- ❌ **No revocation list** - Tokens valid until expiry
- **Risk:** Compromised tokens cannot be invalidated
- **Recommendation:** Add Redis-based token blacklist

### Protected Route Patterns

- ✅ Consistent use of `@jwt_required()`
- ✅ Optional auth: `verify_jwt_in_request(optional=True)` in `jwt_helper.py`

### Role/Permission Handling

- ❌ **No role-based access control (RBAC)**
- **Current:** All authenticated users have same permissions
- **Recommendation:** Add role system if needed

---

## GEMINI API INTEGRATION

### API Client Implementation

**Library:** `google-genai` (official SDK)
- **Initialization:** `genai.Client(api_key=api_key)`
- **Service Pattern:** Modular services in `app/services/gemini/`

### Request/Response Handling

**Services:**
- `ImageTextExtractor` - OCR from images
- `SpeechExtractor` - Speech-to-text from videos
- `ContentClassifier` - Classify content nature
- `HolisticVerifier` - Fact-checking
- `CaptionRelevanceChecker` - Verify caption matches media
- `ContentSearch` - Semantic search

✅ **Good:** Separation of concerns

### Error Handling & Fallbacks

- ✅ Try/except blocks in service methods
- ❌ **No circuit breaker** - Continues retrying on API failures
- **Recommendation:** Add circuit breaker pattern

### Cost Optimization

**Rate Limiting:**
- ✅ `APIRateLimiter` service with sliding window
- **Limits:** RPM, RPD, TPM per model
- **Multi-model support:** ✅ Different limits per model

**Caching:**
- ✅ Caches comment suggestions
- ✅ Caches pre-extraction results (600s TTL)
- ❌ **No embedding cache** - Regenerates on every search

**Batching:**
- ❌ **No request batching** - Each request is individual
- **Recommendation:** Batch embedding requests when possible

### Prompt Management

- ✅ Centralized prompts in `app/prompts/gemini_prompts.py`
- ✅ Uses `get_prompt()` helper

---

## SEMANTIC SEARCH

### Embedding Generation Pipeline

**Model:** `gemini-embedding-001`
- **Dimensions:** 768 (stored as JSON text)
- **Task Types:** `RETRIEVAL_DOCUMENT`, `RETRIEVAL_QUERY`

**Service:** `EmbeddingService`
- `generate_document_embedding()` - For posts/reels
- `generate_query_embedding()` - For search queries

### Vector Storage Solution

- ❌ **Not using pgvector** - Stored as JSON text in PostgreSQL
- **Impact:** Cannot use PostgreSQL native vector similarity
- **Current:** Cosine similarity calculated in Python (numpy)

**Recommendation:** Migrate to `pgvector` extension for:
- Native `<=>` operator (cosine distance)
- Indexed similarity search (HNSW index)
- Better performance at scale

### Indexing Strategy

- ❌ **No vector indexes** - Full table scan for similarity
- **Current:** Loads all embeddings into memory, calculates similarity
- **Performance:** O(n) for n content items

**Recommendation:** Use pgvector HNSW index for O(log n) search

### Search Query Flow

1. Parse structured intent (filters, dates, etc.)
2. Generate query embedding
3. Fetch candidate content (with filters)
4. Calculate cosine similarity
5. Filter by threshold (0.55)
6. Apply dynamic threshold cutoff
7. Keyword validation (strict relevance check)

✅ **Good:** Hybrid structured + semantic search

### Embedding Cache Strategy

- ❌ **No embedding cache** - Regenerates query embeddings
- **Recommendation:** Cache query embeddings (TTL: 1 hour)

### Batch vs Real-Time Embedding

- ✅ **Batch:** Generated in Celery task (`generate_content_embedding_task`)
- ✅ **Real-time:** Query embeddings generated on-demand
- **Recommendation:** Pre-generate embeddings for popular queries

---

## ISSUES & RECOMMENDATIONS

### Critical Issues

| Location | Issue | Category | Severity | Effort to Fix |
|----------|-------|----------|----------|---------------|
| `app/__init__.py`, `processing_status_service.py`, `notification_service.py` | Multiple Redis client instances (no connection pooling) | Performance | High | Medium |
| `models.py` | Embeddings stored as JSON text (not pgvector) | Performance | High | High |
| `routes/*.py` | No refresh token mechanism | Security | Medium | Medium |
| `routes/*.py` | No token revocation/blacklist | Security | Medium | Medium |
| `celery_tasks/*.py` | No idempotency locks on fact-check tasks | Data Integrity | Medium | Low |
| `services/ai_search_service.py` | No embedding cache for queries | Performance | Medium | Low |
| `app/__init__.py` | No Alembic migrations (uses `db.create_all()`) | Maintainability | Medium | Medium |

### Performance Optimizations

1. **Redis Connection Pooling**
   - Create single Redis connection pool factory
   - Share across all services
   - **Impact:** Reduces connection overhead

2. **pgvector Migration**
   - Install `pgvector` extension
   - Migrate `embedding` column to `vector(768)`
   - Add HNSW index
   - **Impact:** 10-100x faster similarity search

3. **Embedding Query Cache**
   - Cache query embeddings (TTL: 1 hour)
   - **Impact:** Reduces Gemini API calls

4. **Cache Stampede Prevention**
   - Add distributed locks for cache warming
   - **Impact:** Prevents duplicate expensive operations

### Scalability Improvements

1. **SSE Connection Management**
   - Implement sticky sessions (nginx `ip_hash`)
   - Monitor Redis connection count
   - Consider WebSocket upgrade

2. **Database Query Optimization**
   - Add database query logging
   - Identify N+1 queries
   - Add missing indexes

3. **Celery Task Chaining**
   - Chain post-upload workflow
   - **Impact:** Better task orchestration

### Security Enhancements

1. **Token Revocation**
   - Add Redis-based token blacklist
   - Check blacklist in JWT loader

2. **Refresh Tokens**
   - Implement refresh token flow
   - Store refresh tokens in Redis

3. **Rate Limiting Gaps**
   - Audit all endpoints for rate limiting
   - Add per-user rate limits (not just per-IP)

### Code Quality / Maintainability

1. **Alembic Migrations**
   - Replace `db.create_all()` with Alembic
   - Version control schema changes

2. **Error Handling**
   - Add circuit breaker for Gemini API
   - Implement retry with exponential backoff

3. **Monitoring & Observability**
   - Add structured logging (JSON format)
   - Add metrics (Prometheus)
   - Add distributed tracing

### Missing Production-Readiness Patterns

1. **Health Checks**
   - ✅ Already implemented (`/api/health/*`)
   - Add dependency health checks (Redis, PostgreSQL, Celery)

2. **Graceful Shutdown**
   - Add signal handlers for Celery workers
   - Drain SSE connections on shutdown

3. **Configuration Management**
   - ✅ Good: Environment-based config
   - Add config validation on startup

---

## ARCHITECTURE DIAGRAM

```
┌─────────────────────────────────────────────────────────────────┐
│                         CLIENT (Browser)                        │
└───────────────────────┬─────────────────────────────────────────┘
                        │
                        │ HTTP/SSE
                        │
        ┌───────────────▼───────────────┐
        │      Flask App (Gunicorn)     │
        │  ┌─────────────────────────┐  │
        │  │   Blueprints (Routes)   │  │
        │  └───────────┬─────────────┘  │
        │              │                 │
        │  ┌───────────▼─────────────┐  │
        │  │   Services Layer        │  │
        │  │  - Gemini Service       │  │
        │  │  - Embedding Service    │  │
        │  │  - Cache Service        │  │
        │  └───────────┬─────────────┘  │
        └──────────────┼────────────────┘
                       │
        ┌──────────────┼──────────────┐
        │              │              │
        ▼              ▼              ▼
┌──────────────┐ ┌──────────┐ ┌──────────────┐
│  PostgreSQL  │ │  Redis   │ │   Celery    │
│  (Neon)      │ │  (4 DBs) │ │   Workers   │
│              │ │          │ │             │
│ - Users      │ │ DB 0:    │ │ - Fact-check│
│ - Posts      │ │  Broker  │ │ - Embedding │
│ - Reels      │ │  Results │ │ - Cleanup   │
│ - Comments   │ │          │ │             │
│ - Likes      │ │ DB 1:    │ └──────────────┘
│ - FactChecks │ │  Cache   │
│ - Notifs     │ │          │
│              │ │ DB 2:    │
│ Embeddings:  │ │  Pub/Sub │
│ (JSON text)  │ │  (SSE)   │
│              │ │          │
│              │ │ DB 3:    │
│              │ │  Rate    │
│              │ │  Limit   │
└──────────────┘ └──────────┘

Redis DB Usage:
├─ DB 0: Celery broker & results
├─ DB 1: Application cache (Flask-Caching)
├─ DB 2: SSE pub/sub (processing status, notifications)
└─ DB 3: Rate limiting (Flask-Limiter, Gemini API)

Data Flow:
1. HTTP Request → Flask Route → Service → Database/Redis
2. Background Task → Celery → Redis Pub/Sub → SSE Stream
3. Cache: Request → Cache Check → DB/API → Cache Store → Response
```

---

## QUESTIONS / CLARIFICATIONS

1. **Vector Database:** Are you planning to migrate to pgvector, or keep Python-based similarity?
2. **Multi-Region:** Is this deployment single-region or multi-region? (affects Redis pub/sub)
3. **Scaling Strategy:** How many Flask workers and Celery workers are planned?
4. **Monitoring:** What monitoring/observability tools are in use?
5. **Backup Strategy:** How are PostgreSQL backups handled?
6. **Redis Persistence:** Is Redis configured with persistence (AOF/RDB)?
7. **CDN:** Are static files (images/videos) served via CDN?

---

## NEXT STEPS

After reviewing this analysis, please specify:
1. Which areas to prioritize for optimization
2. Any specific performance issues you're experiencing
3. Scaling requirements (users, requests/sec)
4. Budget constraints (affects recommendations like pgvector migration)

I'll then provide detailed implementation plans for the selected improvements.

