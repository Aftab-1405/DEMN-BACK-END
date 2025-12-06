# DEMN Backend - AI-Powered Social Media with Fact-Checking

A comprehensive Flask-based backend API for a social media platform with integrated **AI-powered fact-checking**, **content moderation**, and **real-time notifications**. Built with a focus on combating misinformation through intelligent verification workflows.

---

## 📋 Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Database Schema](#database-schema)
- [API Endpoints](#api-endpoints)
- [AI/ML Features](#aiml-features)
- [Background Processing](#background-processing)
- [Caching Strategy](#caching-strategy)
- [Security Features](#security-features)
- [Rate Limiting](#rate-limiting)
- [Real-Time Features](#real-time-features)
- [Getting Started](#getting-started)
- [Environment Variables](#environment-variables)
- [Running the Application](#running-the-application)
- [Application Architecture Patterns](#application-architecture-patterns)
- [System Design](#system-design)

---

## Overview

DEMN is a social media backend designed to combat misinformation by automatically fact-checking user-generated content. Every post and reel uploaded goes through an intelligent verification pipeline that:

1. **Extracts text/speech** from images and videos using OCR and speech recognition
2. **Classifies content nature** as personal or factual
3. **Verifies factual claims** using AI with Google Search grounding
4. **Validates sources** by checking URL accessibility and reliability
5. **Moderates content** for safety violations
6. **Checks content-caption relevance** to detect misleading combinations

---

## Key Features

### 🔍 AI-Powered Fact-Checking
- Automatic text extraction from images (OCR)
- Speech transcription from videos
- Holistic claim verification with **Google Search grounding**
- **URL validation** - Validates source URLs to prevent 404 citation errors
- **Grounding metadata extraction** - Extracts actual sources from Gemini's grounding response
- Content-caption relevance detection (detects misleading content)
- Multi-model AI strategy with automatic failover for cost optimization
- **Centralized prompt management** - All AI prompts in single source of truth

### 📱 Social Media Core
- User registration and authentication with JWT
- Posts with images and captions
- Reels (short-form video content)
- Comments and likes on posts/reels
- Follow/unfollow system
- Personalized feed and explore page
- **AI-powered semantic search** with vector embeddings

### 🔔 Real-Time Features
- Server-Sent Events (SSE) for live notifications
- Processing status streaming during fact-checking
- Real-time notification delivery via Redis pub/sub

### 📊 Analytics Dashboard
- User content statistics
- Engagement metrics (likes, comments)
- Verification status breakdown
- Growth analytics over time
- Platform-wide statistics

### 🔒 Security
- Content moderation using Gemini safety filters
- Profanity detection
- File validation (magic bytes + extension)
- Maximum file sizes: Images 5MB, Videos 20MB

---

## Tech Stack

| Category | Technology |
|----------|------------|
| **Framework** | Flask 3.0 |
| **Database** | PostgreSQL (production) / SQLite (development) |
| **ORM** | SQLAlchemy 2.0 with Flask-SQLAlchemy |
| **Authentication** | Flask-JWT-Extended |
| **Task Queue** | Celery 5.4 with Redis broker |
| **Caching** | Flask-Caching with Redis backend |
| **AI/ML** | Google Gemini API (`google-genai` SDK) |
| **Embeddings** | Google `text-embedding-004` model |
| **Rate Limiting** | Flask-Limiter with Redis storage |
| **Real-Time** | Server-Sent Events (SSE) with Redis pub/sub |
| **Video Processing** | MoviePy for video frame/audio extraction |
| **Image Processing** | Pillow (PIL) |
| **Response Compression** | Flask-Compress |

---

## Project Structure

```
backend/
├── app/
│   ├── __init__.py              # Application factory, extensions initialization
│   ├── models.py                # SQLAlchemy database models
│   ├── tasks.py                 # Legacy Celery task imports
│   │
│   ├── ai_config/               # AI model configurations
│   │   └── gemini_models.py     # Hybrid model strategy with 7 model definitions
│   │
│   ├── celery_tasks/            # Modular Celery task definitions
│   │   ├── __init__.py          # Task exports
│   │   ├── base.py              # Shared task configuration
│   │   ├── cleanup_processing.py    # Clean stuck processing tasks
│   │   ├── cleanup_redis.py         # Clean stale Redis keys
│   │   ├── cleanup_temp_files.py    # Delete old temp files
│   │   ├── comment_suggestions.py   # Generate AI comment suggestions
│   │   ├── fact_check_post.py       # Fact-check posts
│   │   ├── fact_check_reel.py       # Fact-check reels
│   │   ├── generate_embedding.py    # Generate search embeddings
│   │   └── pre_extract.py           # Pre-extract text/speech
│   │
│   ├── middleware/              # Request/response middleware
│   │   ├── logging_config.py    # Async logging with workflow tracking
│   │   └── security.py          # Security headers, input sanitization
│   │
│   ├── prompts/                 # Centralized AI prompt management
│   │   ├── __init__.py          # Prompt exports
│   │   └── gemini_prompts.py    # All Gemini prompts (single source of truth)
│   │
│   ├── routes/                  # API blueprints
│   │   ├── analytics.py         # Analytics endpoints
│   │   ├── auth.py              # Authentication endpoints
│   │   ├── fact_check.py        # Fact-checking endpoints
│   │   ├── notifications.py     # Notification endpoints
│   │   ├── posts.py             # Post CRUD and interactions
│   │   ├── reels.py             # Reel CRUD and interactions
│   │   ├── social.py            # Social features (follow, feed)
│   │   ├── uploads.py           # File upload endpoints
│   │   └── users.py             # User profile endpoints
│   │
│   ├── services/                # Business logic services
│   │   ├── ai_search_service.py           # Hybrid AI-powered search
│   │   ├── api_rate_limiter.py            # Per-model API rate limiting
│   │   ├── cache_invalidation_service.py  # Smart cache invalidation
│   │   ├── comment_suggestion_service.py  # AI comment suggestions
│   │   ├── content_moderation_service.py  # Content safety checking
│   │   ├── embedding_service.py           # Vector embeddings for search
│   │   ├── fact_check_service.py          # Core fact-checking workflow
│   │   ├── gemini_service.py              # Legacy Gemini wrapper (deprecated)
│   │   ├── notification_service.py        # Redis pub/sub notifications
│   │   ├── processing_status_service.py   # SSE status updates
│   │   │
│   │   └── gemini/                        # Modular Gemini service package
│   │       ├── __init__.py                # Package exports
│   │       ├── base.py                    # Base service (rate limits, retries, failover)
│   │       ├── service.py                 # Facade pattern - main entry point
│   │       ├── dependencies.py            # Shared dependencies
│   │       ├── content_classifier.py      # Personal/factual classification
│   │       ├── content_search.py          # Semantic search
│   │       ├── holistic_verifier.py       # Fact verification + URL validation
│   │       ├── image_text_extractor.py    # OCR text extraction
│   │       ├── relevance_checker.py       # Content-caption relevance
│   │       └── speech_extractor.py        # Audio transcription
│   │
│   ├── static/uploads/          # Uploaded media files
│   │   ├── images/
│   │   ├── videos/
│   │   ├── profiles/
│   │   └── temp/
│   │
│   └── utils/                   # Utility functions
│       ├── cache_keys.py        # Centralized cache key generation
│       ├── file_validation.py   # File type and size validation
│       ├── jwt_helper.py        # JWT utility functions
│       └── processing_token.py  # Pre-processing token management
│
├── docs/                        # Documentation
│   ├── AI_SEARCH_IMPLEMENTATION.md
│   ├── CONTENT_MODERATION_FLOW.md
│   ├── ENDPOINT_AUDIT.md
│   ├── FILE_VALIDATION_FLOW.md
│   └── GEMINI_HYBRID_MODELS.md
│
├── migrations/                  # Database migrations
│   └── add_embedding_columns.sql
│
├── backfill_embeddings.py      # Script to generate embeddings for existing content
├── celery_app.py               # Celery application configuration
├── check_redis_celery_keys.py  # Debug script for Redis inspection
├── cleanup_stale_celery_keys.py # Script to clean orphaned Celery keys
├── config.py                   # Environment-specific configurations
├── requirements.txt            # Python dependencies
└── run.py                      # Application entry point
```

---

## Database Schema

### Core Models

#### User
| Field | Type | Description |
|-------|------|-------------|
| id | Integer | Primary key |
| username | String(30) | Unique username |
| email | String(254) | Unique email (RFC 5321 compliant) |
| password_hash | String(255) | Hashed password |
| full_name | String(100) | Display name |
| bio | Text | User biography (150 chars enforced) |
| profile_picture | String(2048) | Profile image URL |
| followers_count | Integer | Denormalized follower count |
| following_count | Integer | Denormalized following count |
| posts_count | Integer | Denormalized post count |

#### Post
| Field | Type | Description |
|-------|------|-------------|
| id | Integer | Primary key |
| user_id | Integer | Foreign key to User |
| image_url | String(2048) | Image file path |
| caption | Text | Post caption (2200 chars max) |
| verification_status | String(20) | pending/verified/disputed/flagged/not_applicable |
| processing_status | String(30) | pending/moderating/extracting_content/verifying_facts/complete/error |
| is_edited | Boolean | Whether post was edited |
| likes_count | Integer | Denormalized like count |
| comments_count | Integer | Denormalized comment count |
| embedding | Text | JSON array of 768-dimension vector |
| embedding_model | String(50) | Model used (default: text-embedding-004) |
| embedding_task_type | String(50) | Task type (default: retrieval_document) |
| embedding_updated_at | DateTime | When embedding was last updated |

#### Reel
Similar to Post but with `video_url` and `thumbnail_url` instead of `image_url`.

#### FactCheck
| Field | Type | Description |
|-------|------|-------------|
| id | Integer | Primary key |
| post_id / reel_id | Integer | Foreign key to content |
| extracted_text | Text | OCR/speech transcript |
| claims_detected | JSON | Array of detected claims |
| verification_results | JSON | Verification details per claim |
| sources | JSON | Reference sources used (validated URLs only) |
| status | String(20) | verified/disputed/unverified/personal/no_claims/context_mismatch |
| edit_suggestions | JSON | Suggested corrections |

#### Notification
| Field | Type | Description |
|-------|------|-------------|
| id | Integer | Primary key |
| user_id | Integer | Recipient user |
| actor_id | Integer | User who triggered notification |
| type | String(20) | follow/like/comment |
| post_id / reel_id | Integer | Related content |
| is_read | Boolean | Read status |

---

## API Endpoints

### Authentication (`/api/auth`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/register` | Create new user account |
| POST | `/login` | Authenticate user |
| GET | `/me` | Get current user profile |
| GET | `/password-requirements` | Get password rules |

### Posts (`/api/posts`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/` | Create new post with image |
| GET | `/` | Get posts feed (paginated) |
| GET | `/<post_id>` | Get single post |
| DELETE | `/<post_id>` | Delete post |
| POST | `/<post_id>/like` | Like a post |
| POST | `/<post_id>/unlike` | Unlike a post |
| POST | `/<post_id>/comments` | Add comment |
| GET | `/<post_id>/comments` | Get comments (paginated) |
| GET | `/<post_id>/comment-suggestions` | AI-generated comment suggestions |
| GET | `/<post_id>/processing-status/stream` | SSE stream for processing status |

### Reels (`/api/reels`)
Same structure as Posts but for video content.

### Social (`/api/social`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/follow/<username>` | Follow a user |
| POST | `/unfollow/<username>` | Unfollow a user |
| GET | `/followers/<username>` | Get user's followers |
| GET | `/following/<username>` | Get user's following |
| GET | `/feed` | Personalized feed from followed users |
| GET | `/explore` | Trending content discovery |

### Users (`/api/users`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/<username>` | Get user profile |
| GET | `/<username>/posts` | Get user's posts |
| GET | `/<username>/reels` | Get user's reels |
| GET | `/<username>/search` | AI-powered search in user's content |
| PUT | `/profile` | Update current user profile |
| POST | `/profile-picture` | Upload profile picture |

### Notifications (`/api/notifications`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Get notifications (paginated) |
| GET | `/unread-count` | Get unread notification count |
| PUT | `/<id>/read` | Mark notification as read |
| PUT | `/mark-all-read` | Mark all as read |
| GET | `/stream` | SSE stream for real-time notifications |

### Analytics (`/api/analytics`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/user/<user_id>` | User analytics dashboard |
| GET | `/user/<user_id>/growth` | User growth over time |
| GET | `/platform` | Platform-wide statistics |
| GET | `/trending` | Trending content |
| GET | `/fact-check-stats` | Fact-checking statistics |

### Uploads (`/api/uploads`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/pre-process` | Pre-process media before upload |
| GET | `/pre-process/<token>/status` | Check pre-processing status |

### Health Checks (`/api/health`)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Overall health status |
| GET | `/database` | Database connection status |
| GET | `/redis` | Redis connection status |
| GET | `/celery` | Celery workers status |
| GET | `/logging` | Async logging system status |

---

## AI/ML Features

### Gemini Model Configuration

The application uses a **hybrid model strategy** to optimize cost, speed, and quality:

| Task | Primary Model | Fallback | Priority |
|------|--------------|----------|----------|
| Holistic Verification | gemini-2.5-flash | gemini-2.5-pro | Critical |
| Relevance Check | gemini-2.5-flash | gemini-2.5-flash-lite | High |
| Content Classification | gemini-2.5-flash-lite | gemini-2.0-flash | Medium |
| Text Extraction (OCR) | gemini-2.0-flash-lite | gemini-2.0-flash | Medium |
| Speech Extraction | gemini-2.0-flash | gemini-2.0-flash-lite | Medium |
| Search | gemini-2.0-flash-lite | gemini-2.5-flash-lite | Low |
| Comment Suggestions | gemini-2.0-flash-lite | gemini-2.5-flash-lite | Low |
| Content Moderation | gemini-2.5-flash-lite | gemini-2.0-flash | Medium |

### Centralized Prompt Management

All AI prompts are managed in `app/prompts/gemini_prompts.py`:

| Prompt Key | Purpose |
|------------|---------|
| `text_extraction` | OCR from images |
| `speech_extraction` | Audio transcription |
| `content_classification` | Personal vs factual classification |
| `holistic_verification` | Full fact-checking with web search |
| `content_caption_relevance` | Detect misleading content-caption pairs |
| `search_narration` | Generate search result narration |
| `semantic_search` | AI-powered content matching |
| `query_expansion` | Expand search queries with synonyms |
| `profanity_check` | Content moderation |
| `moderation_system_instruction` | Safety filter instruction |
| `comment_suggestion` | Generate comment suggestions |

### Fact-Checking Workflow

```
┌─────────────────────────────────────────────────────────────────┐
│                    CONTENT UPLOAD FLOW                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. PRE-PROCESSING (Parallel)                                   │
│     ├── Extract text/speech from media                          │
│     └── Run content moderation check                            │
│                                                                 │
│  2. UPLOAD & CREATE                                             │
│     ├── Validate processing token                               │
│     ├── Save file and create database record                    │
│     └── Dispatch fact-check Celery task                         │
│                                                                 │
│  3. FACT-CHECK TASK (Background)                                │
│     ├── Check Redis cache for pre-extracted content             │
│     ├── Content-Caption Relevance Check ──┬── Mismatch? → Flag  │
│     │                                     └── Match? → Continue │
│     ├── Check for no content → Auto-publish as "no_claims"      │
│     ├── Holistic Verification (classification + fact-check)     │
│     │   ├── Personal content → Auto-publish                     │
│     │   └── Factual content → Verify with Google Search         │
│     │       ├── Extract grounding metadata from response        │
│     │       ├── Validate source URLs (parallel HEAD requests)   │
│     │       └── Filter out broken/invalid URLs                  │
│     └── Save results and update status                          │
│                                                                 │
│  4. SSE STATUS UPDATES                                          │
│     └── Real-time progress via Redis pub/sub                    │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Grounding & Source Validation

The `holistic_verifier.py` module includes:

1. **Google Search Grounding** - Uses `types.Tool(google_search=types.GoogleSearch())` for real-time web search
2. **Grounding Metadata Extraction** - Extracts sources from `response.candidates[0].grounding_metadata`
3. **URL Validation** - Validates URLs with HEAD requests before including in results
4. **Parallel Validation** - Uses `ThreadPoolExecutor` for concurrent URL checks
5. **Source Filtering** - Removes Google search URLs, invalid URLs, and duplicates

### AI Search (Semantic + Structured)

The search system combines:
1. **Structured filters** - Date ranges, verification status, content type
2. **Semantic search** - Vector embeddings (768-dim) for content similarity
3. **Query expansion** - AI-powered synonym expansion for better recall

---

## Background Processing

### Celery Tasks

| Task | Description | Schedule |
|------|-------------|----------|
| `fact_check_post_task` | Fact-check a post | On demand |
| `fact_check_reel_task` | Fact-check a reel | On demand |
| `pre_extract_content_task` | Extract text/speech from media | On demand |
| `generate_content_embedding_task` | Generate search embedding | After fact-check |
| `generate_comment_suggestions_task` | Generate AI comment suggestions | On demand |
| `cleanup_old_processing_tasks` | Clean stuck tasks | Every hour |
| `cleanup_temp_files` | Delete temp files older than 10 min | Every 10 min |
| `cleanup_redis_cache` | Clean stale Redis keys | Every 10 min |

### Running Celery

```bash
# Start worker
celery -A celery_app.celery_app worker -l info -Q fact_checking -P gevent

# Start beat scheduler (for periodic tasks)
celery -A celery_app.celery_app beat -l info
```

---

## Caching Strategy

### Redis Database Separation

| Database | Purpose |
|----------|---------|
| DB 0 | Celery broker and results |
| DB 1 | Application cache (Flask-Caching) |
| DB 2 | Processing status pub/sub |
| DB 3 | Rate limiting storage |

### Cache Patterns

- **Feed caches**: 60 seconds TTL, per-user keys
- **Single content**: 120 seconds TTL
- **Comment suggestions**: 1 hour TTL (deterministic per caption)
- **Password requirements**: 1 hour TTL (static config)
- **Analytics**: 60 seconds TTL

### Cache Invalidation

The `cache_invalidation_service` automatically invalidates related caches when models change:
- Post update → Invalidate post cache, feed cache, user profile cache
- New comment → Invalidate post cache, comments cache
- New like → Invalidate post cache, user cache

---

## Security Features

### Authentication
- JWT tokens with 24-hour expiration
- Password requirements: 8+ chars, uppercase, lowercase, digit, special char
- Account lockout after 5 failed logins (15-minute lockout)

### Content Security
- Content moderation using Gemini safety filters
- Profanity detection
- File validation (magic bytes + extension)
- Maximum file sizes: Images 5MB, Videos 20MB

### Request Security
- CORS with explicit origin validation in production
- Origin header validation for state-changing requests
- Request ID tracking for logging
- Security headers (X-Content-Type-Options, X-Frame-Options, etc.)
- Input sanitization (HTML stripping, length limits)

---

## Rate Limiting

### Default Limits (Development)
| Endpoint Category | Limit |
|-------------------|-------|
| Registration | 100/hour |
| Login | 100/minute |
| Post Creation | 200/hour |
| Post Deletion | 150/hour |
| Comments | 60/hour |
| Likes | 120/hour |
| Feed/Lookup | 1000/hour |
| AI Search | 200/hour |
| Fact-Check | 300/hour |

### Production Limits
Production uses stricter limits (e.g., 5 registrations/hour, 20 posts/hour).

---

## Real-Time Features

### Server-Sent Events (SSE)

1. **Notification Stream** (`/api/notifications/stream`)
   - Real-time notification delivery
   - Authentication via query parameter token
   - Redis pub/sub channel per user

2. **Processing Status Stream** (`/api/posts/<id>/processing-status/stream`)
   - Live fact-check progress updates
   - Progress percentage and status messages
   - Automatic completion detection

### SSE Implementation Details
- Direct passthrough to prevent Flask buffering
- Heartbeat messages every 0.5 seconds
- Database polling fallback if Redis messages are delayed
- Proper cleanup on client disconnect

---

## Getting Started

### Prerequisites

- Python 3.11+
- Redis Server
- PostgreSQL (production) or SQLite (development)

### Installation

```bash
# Clone repository
git clone <repository-url>
cd backend

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows
.\venv\Scripts\activate
# Linux/Mac
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

---

## Environment Variables

Create a `.env` file in the backend directory:

```env
# Flask Configuration
FLASK_ENV=development
FLASK_DEBUG=True
SECRET_KEY=your-secret-key-change-in-production
JWT_SECRET_KEY=your-jwt-secret-key-change-in-production

# Database
DATABASE_URL=postgresql://user:password@localhost:5432/demn_db
# Or for SQLite (development)
# DATABASE_URL=sqlite:///india.db

# Redis
REDIS_URL=redis://localhost:6379/1
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0
PROCESSING_STATUS_REDIS_URL=redis://localhost:6379/2
CACHE_REDIS_URL=redis://localhost:6379/1
RATELIMIT_STORAGE_URL=redis://localhost:6379/3

# Gemini AI
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MAX_OUTPUT_TOKENS=8192

# CORS (comma-separated list)
CORS_ORIGINS=http://localhost:5173,http://localhost:3000

# Logging
LOG_LEVEL=INFO
LOG_FORMAT=colored
```

---

## Running the Application

### Development Mode

```bash
# Terminal 1: Start Redis (if not running)
redis-server

# Terminal 2: Start Flask server
python run.py

# Terminal 3: Start Celery worker
celery -A celery_app.celery_app worker -l info -Q fact_checking -P gevent

# Terminal 4: Start Celery beat (for scheduled tasks)
celery -A celery_app.celery_app beat -l info
```

### Production Mode

```bash
# Using Gunicorn
gunicorn -w 4 -b 0.0.0.0:5000 "run:app"
```

---

## Application Architecture Patterns

### Design Patterns Used

1. **Application Factory Pattern**
   - `create_app()` function for flexible app creation
   - Environment-specific configuration loading
   - Enables testing with different configurations

2. **Service Layer Pattern**
   - Business logic encapsulated in service classes
   - Routes remain thin, delegating to services
   - Easier unit testing and code reuse

3. **Facade Pattern (Gemini Service)**
   - `GeminiService` provides unified interface
   - Hides complexity of multiple AI modules
   - Individual modules handle specific tasks

4. **Repository Pattern (via SQLAlchemy)**
   - Models with query methods
   - Relationship loading optimization (joinedload)
   - Denormalized counters for performance

5. **Task Queue Pattern**
   - CPU-intensive work offloaded to Celery
   - Background processing doesn't block requests
   - Retry logic with exponential backoff

6. **Observer Pattern (Pub/Sub)**
   - Redis pub/sub for real-time notifications
   - SSE for push-based client updates
   - Decoupled event publishers and subscribers

7. **Strategy Pattern (AI Models)**
   - Task-to-model mapping for flexibility
   - Fallback models when primary is rate-limited
   - Easy to swap models without code changes

8. **Cache-Aside Pattern**
   - Check cache before database
   - Populate cache on miss
   - Smart invalidation on updates

### SOLID Principles

- **Single Responsibility**: Each service/module handles one domain
- **Open/Closed**: New AI models can be added without modifying core logic
- **Dependency Inversion**: Services depend on abstractions (config), not concrete implementations

---

## System Design

### Current Architecture

```
                                    ┌─────────────────┐
                                    │   Frontend      │
                                    │  (React/Vite)   │
                                    └────────┬────────┘
                                             │
                                             ▼
                                    ┌─────────────────┐
                                    │   Flask API     │
                                    │   (run.py)      │
                                    └────────┬────────┘
                                             │
                 ┌───────────────────────────┼───────────────────────────┐
                 │                           │                           │
                 ▼                           ▼                           ▼
        ┌─────────────────┐        ┌─────────────────┐        ┌─────────────────┐
        │   PostgreSQL    │        │     Redis       │        │  Celery Worker  │
        │   (Database)    │        │   (Cache/MQ)    │        │  (Background)   │
        └─────────────────┘        └─────────────────┘        └────────┬────────┘
                                                                       │
                                                              ┌────────┴────────┐
                                                              │   Gemini API    │
                                                              │   (Google AI)   │
                                                              └─────────────────┘
```

### Gemini Service Architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                              GeminiService (Facade)                          │
│                                  service.py                                  │
├──────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐            │
│  │ ImageTextExtractor│  │ SpeechExtractor  │  │ ContentClassifier│           │
│  │  (OCR)            │  │  (Transcription) │  │  (Personal/Fact) │           │
│  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘            │
│           │                     │                     │                      │
│  ┌────────┴─────────┐  ┌────────┴─────────┐  ┌────────┴─────────┐            │
│  │ HolisticVerifier │  │ RelevanceChecker │  │  ContentSearch   │            │
│  │ (Fact-check +    │  │ (Caption match)  │  │  (Semantic)      │            │
│  │  URL validation) │  │                  │  │                  │            │
│  └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘            │
│           │                     │                     │                      │
│           └─────────────────────┴─────────────────────┘                      │
│                                 │                                            │
│                    ┌────────────┴────────────┐                               │
│                    │     GeminiBaseService   │                               │
│                    │  (Rate limits, retries, │                               │
│                    │   model failover)       │                               │
│                    └────────────┬────────────┘                               │
│                                 │                                            │
│                    ┌────────────┴────────────┐                               │
│                    │   Centralized Prompts   │                               │
│                    │  (gemini_prompts.py)    │                               │
│                    └─────────────────────────┘                               │
│                                                                              │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Future Improvements

1. **Horizontal Scaling**
   - Add load balancer (nginx/HAProxy)
   - Multiple Flask instances
   - Redis cluster for high availability

2. **Microservices Migration**
   - Separate fact-checking service
   - Dedicated notification service
   - Content delivery network for media

3. **Search Improvements**
   - Dedicated vector database (Pinecone/Weaviate)
   - Full-text search with Elasticsearch
   - Personalized ranking algorithms

4. **AI Enhancements**
   - Fine-tuned fact-checking model
   - Multi-language support
   - Claim confidence scoring

5. **Monitoring & Observability**
   - Distributed tracing (Jaeger)
   - Metrics aggregation (Prometheus)
   - Centralized logging (ELK stack)

6. **Performance Optimizations**
   - Read replicas for database
   - CDN for static media
   - GraphQL for flexible queries

---

## License

This project is proprietary and confidential.

---

## Contributing

1. Create a feature branch
2. Write tests for new functionality
3. Ensure all tests pass
4. Run `ruff check` and `ruff format` before committing
5. Submit a pull request

---

## Support

For issues or questions, please contact the development team.
