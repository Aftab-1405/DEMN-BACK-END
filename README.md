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

D.E.M.N is a modular monolith. The Flask API and Celery workers run the same
application code and use one database. Start them with the existing commands.
The module split requires no schema or configuration migration.

| Feature under `app/modules/` | Responsibilities |
| --- | --- |
| `accounts` | Authentication, tokens, users, profiles and follow relationships |
| `content` | Posts, reels, comments, likes, chat, moderation and public feeds |
| `social` | Follow actions, personalized feeds and explore |
| `verification` | Fact checks, approvals and reports |
| `media` | Uploads, preprocessing and progress streams |
| `notifications` | Notification creation, inbox and live delivery |
| `search` | Structured and semantic search, embedding generation |
| `analytics` | User, growth, platform, trending and fact-check reports |

### Making a change

- Register blueprints in `app/modules/__init__.py`. The application factory binds shared extensions from `app/extensions.py` before loading handlers. Operational endpoints live in `app/health.py`.
- Keep HTTP arguments, decorators and response codes in handlers. Call another feature through its service, for example `app.modules.notifications.service.create_notification`. Avoid imports between route handlers.
- Define each model in its owning module. Export new mappings from `app/models.py` so startup and workers see the full SQLAlchemy registry. Existing cross-feature reads use this shared model surface.
- For a public feed change, start in `content/posts/read.py` or `content/reels/read.py`. Both use `content/feeds.py` for response assembly and `content/repository.py` for queries. Mixed feeds follow the same split under `social/`. Some other handlers still perform direct ORM operations.
- Keep shared Gemini and cache adapters in `app/services/`. Worker entry points stay in `app/celery_tasks/` with stable exports in `app/tasks.py`. Deploy workers and API from the same revision.
- Run `python -m pytest -q` from the backend root. The contract suite uses SQLite and in-process caching without an external broker, database or AI API.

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

```mermaid
flowchart TD
    subgraph PRE["1. PRE-PROCESSING (Parallel)"]
        A1[Extract text/speech from media]
        A2[Run content moderation check]
    end

    subgraph UPLOAD["2. UPLOAD & CREATE"]
        B1[Validate processing token]
        B2[Save file and create database record]
        B3[Dispatch fact-check Celery task]
        B1 --> B2 --> B3
    end

    subgraph FACTCHECK["3. FACT-CHECK TASK (Background)"]
        C1[Check Redis cache for pre-extracted content]
        C2{Content-Caption Relevance Check}
        C3[Check for no content]
        C4{Holistic Verification}
        C5[Save results and update status]

        C1 --> C2
        C2 -->|Mismatch| FLAG[Flag Content]
        C2 -->|Match| C3
        C3 -->|No content| PUBLISH1["Auto-publish as 'no_claims'"]
        C3 -->|Has content| C4
        C4 -->|Personal content| PUBLISH2[Auto-publish]
        C4 -->|Factual content| VERIFY[Verify with Google Search]
        VERIFY --> EXTRACT[Extract grounding metadata]
        EXTRACT --> VALIDATE[Validate source URLs]
        VALIDATE --> FILTER[Filter out broken/invalid URLs]
        FILTER --> C5
        FLAG --> C5
        PUBLISH1 --> C5
        PUBLISH2 --> C5
    end

    subgraph SSE["4. SSE STATUS UPDATES"]
        D1[Real-time progress via Redis pub/sub]
    end

    PRE --> UPLOAD --> FACTCHECK --> SSE
```

### Grounding & Source Validation

The `holistic_verifier.py` module includes:

1. **Google Search Grounding** - Uses `types.Tool(google_search=types.GoogleSearch())` for real-time web search
2. **Grounding Metadata Extraction** - Extracts sources from `response.candidates[0].grounding_metadata`
3. **URL Validation** - Validates URLs with HEAD requests before including in results
4. **Parallel Validation** - Uses `ThreadPoolExecutor` for concurrent URL checks
5. **Source Filtering** - Removes Google search URLs, invalid URLs, and duplicates

### AI Search (Semantic + Structured)

Search applies author and content filters before cosine ranking. PostgreSQL
can rank all matching posts and reels using the optional pgvector migration.
SQLite and unmigrated databases retain the Python scorer. See the
[setup, rollback and benchmark instructions](docs/native-vector-search.md).
Structured-only searches bypass vector ranking.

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
   - Feed and analytics routes delegate to feature services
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

```mermaid
flowchart TD
    FRONTEND["Frontend<br/>(React/Vite)"] --> FLASK["Flask API<br/>(run.py)"]

    FLASK --> POSTGRES[("PostgreSQL<br/>(Database)")]
    FLASK --> REDIS[("Redis<br/>(Cache/MQ)")]
    FLASK --> CELERY["Celery Worker<br/>(Background)"]

    CELERY --> GEMINI["Gemini API<br/>(Google AI)"]
```

### Gemini Service Architecture

```mermaid
flowchart TD
    subgraph FACADE["GeminiService (Facade) - service.py"]
        direction TB

        subgraph EXTRACTORS["Extractors"]
            IMG["ImageTextExtractor<br/>(OCR)"]
            SPEECH["SpeechExtractor<br/>(Transcription)"]
            CLASS["ContentClassifier<br/>(Personal/Fact)"]
        end

        subgraph PROCESSORS["Processors"]
            HOLISTIC["HolisticVerifier<br/>(Fact-check + URL validation)"]
            RELEVANCE["RelevanceChecker<br/>(Caption match)"]
            SEARCH["ContentSearch<br/>(Semantic)"]
        end

        IMG --> HOLISTIC
        SPEECH --> RELEVANCE
        CLASS --> SEARCH

        HOLISTIC --> BASE
        RELEVANCE --> BASE
        SEARCH --> BASE

        BASE["GeminiBaseService<br/>(Rate limits, retries, model failover)"]

        BASE --> PROMPTS["Centralized Prompts<br/>(gemini_prompts.py)"]
    end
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
