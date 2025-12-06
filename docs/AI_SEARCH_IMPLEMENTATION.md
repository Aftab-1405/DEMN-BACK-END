# AI Search Architecture & Implementation

This document is the single source of truth for how AI search works inside the backend. It covers the embedding pipeline, query parsing, ranking, caching, and the operational touch points across the codebase.

---

## 1. System Overview

- **Endpoints:** `POST /api/users/<username>/ai-search` (implementation in `app/routes/users.py`)
- **Orchestrator:** `AiSearchService` (`app/services/ai_search_service.py`)
- **Vector store:** Postgres columns (`posts.embedding`, `reels.embedding`) populated with Gemini embeddings
- **Embedding pipeline:** `app/services/embedding_service.py`, `app/tasks.py:generate_content_embedding_task`, and `backfill_embeddings.py`
- **Cache layer:** Flask-Caching + Redis, keys managed manually (`ai_search:{username}:{query_hash}`)
- **Invalidation:** Centralized in `app/services/cache_invalidation_service.py`

---

## 2. Component Architecture

| Layer | Responsibility | Key Files |
|-------|----------------|-----------|
| Controller | Auth, rate limit, cache key, delegates to service | `app/routes/users.py` |
| Service | Intent parsing, SQL filters, embedding lookup, ranking | `app/services/ai_search_service.py` |
| Embedding Service | Document building, Gemini API calls, cosine math | `app/services/embedding_service.py` |
| Background Jobs | Generate/store embeddings post fact-check | `app/tasks.py`, `backfill_embeddings.py` |
| Cache & Invalidation | Manual cache get/set, registry-driven invalidation | `app/routes/users.py`, `app/services/cache_invalidation_service.py` |

---

## 3. Flow Charts

### 3.1 Content Embedding Lifecycle
```
[User uploads Post/Reel]
        |
        v
[moderate_and_fact_check_* Celery tasks]
        |
        v
[FactCheck stored + extracted text]
        |
        v
[generate_content_embedding_task]
        |
        v
[EmbeddingService.build_embedding_document]
        |
        v
[Gemini text-embedding-004 call]
        |
        v
[Embedding persisted to posts/reels table]
```

### 3.2 Search Request Path
```
[POST /api/users/<username>/ai-search]
        |
        v
[Route validates JWT + rate limit]
        |
        v
[AiSearchService.run()]
        |
        +--> [Structured Intent Parser]
        |       - Content type, verification, processing, fact-check, edit flags
        |       - Date ranges (explicit + natural language)
        |       - Engagement thresholds (likes/comments)
        |
        +--> [Structured-only branch?] --yes--> SQL + pagination --> response
        |
        +--> [Hybrid branch]
                |
                v
        [SQL candidate fetch (<=200 rows with embeddings)]
                |
                v
        [Query embedding via Gemini]
                |
                v
        [Cosine similarity + dynamic cutoff]
                |
                v
        [Keyword re-check to remove false positives]
                |
                v
        [Hydrate rows + attach metadata + similarity scores]
```

### 3.3 Cache & Invalidation
```
           Cache key = ai_search:{username}:{sha256(query)}
                     |
   +----------- Cache Miss? ------------+
   |                                     |
  No --> return cached JSON              Yes --> run service --> cache response (TTL 60s)

Invalidation Triggers:
-----------------------------------
Post/Reel Create/Update/Delete --> cache_invalidation_service.invalidate_cache()
    -> pattern: ai_search:{author_username}:*
```

---

## 4. Embedding Pipeline

### 4.1 Rich Document Assembly
- `EmbeddingService.build_embedding_document(content_type, instance, fact_check)`
- Fields included per record:
  - Content metadata: ID, type, author username/full name
  - Caption text
  - Verification status, processing status, fact-check status
  - Engagement metrics: likes_count, comments_count
  - Edit flag, created/updated timestamps (ISO format)
  - Media references (image/video/thumbnail URLs)
  - Fact-check payloads: extracted_text, claims_detected, verification_results, sources
- Resulting string is truncated to ~2k chars before embedding to stay within the Gemini limit.

### 4.2 Background Task
- `generate_content_embedding_task` (Celery, defined in `app/tasks.py`)
  - Triggered after fact-check completion for posts and reels.
  - Builds the document snapshot, generates embeddings via `EmbeddingService`, and writes JSON into `Post.embedding` / `Reel.embedding`.
  - Stores model metadata (`embedding_model`, `embedding_task_type`, `embedding_updated_at`).
  - Retries automatically (max 3) when the Gemini API fails.

### 4.3 Backfill Script
- `python backfill_embeddings.py`
  - Scans for records where `embedding IS NULL`.
  - Reuses the same document builder + embedding service to populate historical rows.
  - Provides success/fail/skip counts for both posts and reels.

---

## 5. Query Parsing & Structured Filtering

`AiSearchService._parse_structured_intent` handles every known pattern before the semantic layer runs.

| Feature | Inputs recognized | Result |
|---------|-------------------|--------|
| Content type | “post”, “reel”, “my reels”, etc. | `content_types` set |
| Status synonyms | verified, approved, disputed, fake, spam, under review, needs correction (and more) | `verification_status` or `fact_check_status` |
| Processing state | pending, processing, classified, completed, failed, error, blocked | `processing_status` |
| Edit hints | “unedited”, “original”, “edited” | `is_edited` |
| Counts | “more than 500 likes”, “under 10 comments” | `min/max likes/comments` |
| Result limits | “latest 3”, “top 5”, “show first” | `limit`, `order` |
| Date ranges (explicit) | `between 2025-01-01 and 2025-03-31` or `from 1 jan 2025 to 30 dec 2025` | `date_from`, `date_to` |
| Relative dates | “last 2 weeks”, “3 months ago”, “past 24 hours” | `date_from` + optional `date_to` |

Only after the parser runs do we decide whether the request is:
- **Structured-only:** no semantic tokens left; we run pure SQL and stop.
- **Hybrid:** at least one semantic token remains; we feed that text to the embedding model.

---

## 6. Semantic Ranking & Result Gating

1. **Candidate selection:** SQL query limited to 200 items per content type, filtered by the structured intent settings.
2. **Embedding lookup:** Reels/posts missing embeddings are skipped. If everything is missing, the user gets a “no embeddings yet” explanation.
3. **Cosine similarity:** Calculated via `EmbeddingService.batch_similarity_search`.
4. **Dynamic cutoff:** Only keep matches whose similarity is within `0.08` of the top score and in any case not below `0.25`. Ensures we don’t surface low-signal items when there is a clear winner.
5. **Keyword verification:** Remaining results are re-checked to make sure the caption/fact-check text actually contains at least one of the semantic tokens. If nothing survives, we still return the single best match so the user isn’t left empty-handed when data is scarce.
6. **Response metadata:** Every item includes `similarity_score`, `content_type`, any available fact-check snippet, and the service reports `search_method`, `structured_filters`, `scope`, `semantic_query_used`, and `optimization_stats`.

---

## 7. Response Contract

```json
{
  "results": [
    {
      "id": 123,
      "content_type": "post",
      "caption": "...",
      "verification_status": "flagged",
      "similarity_score": 0.81,
      "fact_check": {
        "status": "flagged",
        "extracted_text": "..."
      },
      "created_at": "2025-01-12T09:00:00Z",
      "... additional Post/Reel fields ..."
    }
  ],
  "query": "latest 2 disputed reels about inflation",
  "semantic_query_used": "disputed reels inflation",
  "search_method": "hybrid_structured_semantic",
  "structured_filters": [
    "content_type:reel",
    "verification:flagged",
    "limit:2",
    "order:desc"
  ],
  "scope": ["reel"],
  "similarity_threshold": 0.2,
  "optimization_stats": {
    "total_with_embeddings": 74,
    "final_results": 2,
    "avg_similarity": 0.78,
    "structured_filters_applied": true
  }
}
```

---

## 8. Caching & Invalidation

- **Cache strategy:** Manual cache-aside in `app/routes/users.py`, TTL 60 seconds per unique `(username, normalized query)`.
- **Key format:** `ai_search:{username}:{sha256(query.lower().strip())[:16]}`
- **Invalidation:** Centralized `cache_invalidation_service` registers patterns:
  - `model='Post'` or `model='Reel'` create/update/delete → delete `ai_search:{author_username}:*`
- **Headers:** Route sets `X-Cache` to `HIT` or `MISS` so clients can confirm caching behavior.

---

## 9. Configuration & Operations

| Task | Details |
|------|---------|
| Gemini API key | `GEMINI_API_KEY` in environment; required for both embeddings and search |
| Model selection | `EmbeddingService.model_name` currently `gemini-embedding-001` (text-embedding-004 under the hood) |
| Similarity tuning | `SIMILARITY_THRESHOLD`, `DYNAMIC_THRESHOLD_DELTA`, and `MAX_RESULTS` stored in `AiSearchService` constants |
| Backfill | `python backfill_embeddings.py` (rerun after schema/model changes) |
| Monitoring | Celery logs show every embedding generation step. Search logs surfaced via Flask logger on exceptions. |
| Rate limiting | `@limiter.limit(get_rate_limit('RATELIMIT_AI_SEARCH'))` in controller |

---

## 10. Implementation Checklist

1. **Database ready?** Run `migrations/add_embedding_columns.sql`.
2. **Embeddings populated?** Keep Celery worker running; optionally re-run `backfill_embeddings.py`.
3. **Cache + Redis running?** Required for AI search cache and invalidation.
4. **Need to adjust query understanding?** Update keyword/phrase maps in `AiSearchService.STATUS_KEYWORD_MAPPINGS`, `STRUCTURED_KEYWORDS`, or add new parsing helpers.
5. **Need more metadata in embeddings?** Extend `EmbeddingService.build_embedding_document`.

This document replaces previous piecemeal notes (`VECTOR_EMBEDDING_IMPLEMENTATION.md`, `GEMINI_EMBEDDING_RESEARCH.md`), ensuring the AI search implementation is explained end-to-end in one place.

