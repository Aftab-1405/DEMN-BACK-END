# Content Moderation Service & Workflow

This document explains how the new Gemini-backed moderation pipeline works end-to-end: from file upload, through pre-processing, background moderation, and real-time client updates.

---

## High-Level Architecture

```mermaid
flowchart TD
    A[Client Upload] -->|/api/uploads/pre-extract| B[Pre-processing Task]
    B -->|Gemini OCR/ASR + Media Moderation| C{Moderation Result}
    C -->|Rejected| D[Return 4xx + Error]
    C -->|Passed| E[Store Redis Cache<br>processing_token]
    E -->|/api/posts or /api/reels| F[Create Record + Save File]
    F -->|processing_token| G[Celery moderate_and_fact_check_*]
    G -->|Redis hit| H[Skip re-run for media]
    G -->|No cache / caption| I[Gemini re-check caption/media]
    I -->|Rejected| J[Delete file + DB row<br>Publish SSE 'rejected']
    I -->|Approved| K[Fact-check + Embedding]
    K -->|Status updates| L[SSE/Status Stream]
    L -->|progress/status| M[Frontend Progress Tracker]
```

---

## Components

### 1. Pre-processing Pipeline (`/api/uploads/pre-extract`)

Purpose: block unsafe media as early as possible and extract OCR/ASR for downstream tasks.

- Saves the uploaded media to a **temp** directory.
- Launches `pre_extract_content_task` (see `app/tasks.py`):
  - Runs **two threads** in parallel:
    1. OCR (images) or speech extraction (videos) via Gemini.
    2. Media moderation (`moderate_image` / `moderate_video`) using `ContentModerationService`.
  - If Gemini flags the media: returns `success: false` to the client (no DB entry created).
  - If pass: caches a JSON blob in Redis under `pre_extract:<processing_token>` for 10 minutes containing:
    ```json
    {
      "extracted_content": "<OCR/ASR text>",
      "file_path": "/app/static/uploads/temp/<token>.mp4",
      "content_type": "video",
      "extraction_time": "2025-11-27T10:50:21.123Z",
      "moderation_passed": true
    }
    ```
- Returns `{ processing_token, extracted_length }` to the frontend.

### 2. Content Moderation Service (`app/services/content_moderation_service.py`)

Central wrapper around Gemini Safety API:

- Initializes Google `genai.Client` with `gemini-2.5-flash-lite` (override via `GEMINI_MODERATION_MODEL`).
- Defines default `SafetySetting`s for hate speech, harassment, explicit, and dangerous content (`BLOCK_LOW_AND_ABOVE` for each).
- Provides:
  - `moderate_text(text)` – echoes content to trigger output safety filters; fails closed.
  - `moderate_image(path)` – encodes file, sends to Gemini, parses JSON.
  - `moderate_video(path)` – extracts middle frame via MoviePy + PIL, moderates like an image.
  - `moderate_content(...)` – convenience method used by legacy code; still available.
- Errors/connections default to `is_safe=False` so the pipeline errs on the safe side.

### 3. Upload Endpoints (`/api/posts`, `/api/reels`)

We now **require** `processing_token` on every upload (Postman can’t bypass pre-processing):

1. Validate file size/extension.
2. Require `processing_token` and read the cache (`redis_client.get(f'pre_extract:{token}')`).
3. Reject if token missing/expired or if `moderation_passed` is false.
4. Save file (permanent location), create DB row with `processing_status='pending_moderation'`.
5. Kick off Celery task `moderate_and_fact_check_post_task` or `_reel_task` with the same token.

### 4. Background Celery Tasks (`app/tasks.py`)

#### Common behavior

- Acquire per-content lock to prevent double-processing.
- Load row from DB, check Redis cache via `processing_token`.
- If cache indicates moderation already passed, skip re-running media moderation but still verify captions (users may edit text after pre-processing).
- If cache missing or negative, rerun `ContentModerationService` on the stored file.
- Rejections trigger:
  - File deletion.
  - SSE status `rejected` with reason/violations.
  - `cleanup_rejected_post/reel` helper that decrements counters, removes DB row, invalidates caches.

#### Posts (`moderate_and_fact_check_post_task`)

Steps:
1. Caption moderation (always).
2. Profanity check (counts >3 trigger warning/flag).
3. Image moderation (skip if cached).
4. Fact-check service + embeddings.
5. SSE progress updates at each step.

#### Reels (`moderate_and_fact_check_reel_task`)

Steps:
1. Caption moderation (if present).
2. Video moderation (skip if cached).
3. Speech extraction classification & holistic verification (fact-check).
4. SSE updates + embeddings.

### 5. Real-time Status Streaming (SSE)

- Endpoints:
  - Posts: `/api/posts/<id>/processing-status/stream?token=<JWT>`
  - Reels: `/api/reels/<id>/processing-status/stream?token=<JWT>`
- Backend publishes status via Redis pub/sub (see `processing_status_service`).
- SSE sends a live JSON payload, e.g.:
  ```json
  {
    "post_id": 123,
    "processing_status": "moderating",
    "verification_status": "pending",
    "progress": 20,
    "message": "Checking content safety...",
    "step": "1/3",
    "reason": "...",            // only on rejection
    "violations": ["nudity"]    // only on rejection
  }
  ```
- Frontend listens with `EventSource` and updates the progress tracker instantly.

---

## End-to-End Flow Summary

1. **Client upload** file to `/api/uploads/pre-extract`.
2. **Pre-processing** runs Gemini OCR + moderation in parallel; cache results and emit `processing_token`.
3. **Client** submits final `/api/posts` or `/api/reels` with the token.
4. **Backend** validates token, saves file, enqueues Celery task.
5. **Celery** uses the cache to avoid redundant Gemini calls, re-checks captions, deletes unsafe content.
6. **Status updates** are pushed to clients in real time via SSE until the task finishes (complete/rejected/error).

---

## Operational Notes

- `processing_token` TTL is 10 minutes; uploads must happen within that window.
- Missing cache ⇒ the background task reruns moderation & extraction to guarantee safety.
- Cleanup tasks periodically remove stale temp files and stale Redis keys.
- All moderation paths fail closed—any exception leads to `is_safe=False`.

---

## Future Enhancements (Optional)

- Persist detailed moderation reports (violations/reasons) in Redis to reuse wording even after cache expiry.
- Surface moderation/fact-check results directly in the initial upload response for better UX.
- Add metrics dashboards for moderation-pass/fail rates and cache hit ratios.

---

**Questions?** Ping the backend team in `#moderation-pipeline`.

