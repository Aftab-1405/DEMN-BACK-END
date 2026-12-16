"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. GEMINI API FLOW: Step 1/4 → fact_check_post() - Check Redis cache, extract text from image
  2. GEMINI API FLOW: Step 2/4 → classify_content_nature() - Determine if content has verifiable claims
  3. GEMINI API FLOW: Step 3/4 → verify_holistic_content() - Fact-check claims, verify against knowledge
  4. GEMINI API FLOW: Step 4/4 → verify_content_caption_relevance() - Security check for context mismatch
  5. DATABASE FLOW          → Create/update FactCheck records, update Post/Reel verification_status
  6. REDIS FLOW            → Cache lookup for pre-extracted content (smart retry logic)
═══════════════════════════════════════════════════════════
"""

import logging
import os
from datetime import datetime, timezone

from app.extensions import get_redis_client
from app.models import FactCheck, Post, Reel, db
from app.services.gemini_service import GeminiService
from app.utils.cache_keys import processing_token_cache_key

logger = logging.getLogger(__name__)


# Import cache invalidation service - will be used after commits
def _invalidate_fact_check_cache(fact_check, content_obj=None):
    """Helper to invalidate caches after FactCheck creation/update"""
    try:
        from app.services.cache_invalidation_service import invalidate_cache

        # Invalidate FactCheck-related caches (status endpoints)
        invalidate_cache(
            model="FactCheck",
            operation="create" if fact_check.id is None else "update",
            instance=fact_check,
        )

        # Invalidate content-related caches if content object provided
        if content_obj:
            if isinstance(content_obj, Post):
                invalidate_cache(
                    model="Post",
                    operation="update",
                    instance=content_obj,
                    changed_fields=["verification_status", "processing_status"],
                )
            elif isinstance(content_obj, Reel):
                invalidate_cache(
                    model="Reel",
                    operation="update",
                    instance=content_obj,
                    changed_fields=["verification_status", "processing_status"],
                )
    except Exception as e:
        # Don't fail the main operation if cache invalidation fails
        logger.warning(
            f"Cache invalidation failed for FactCheck {fact_check.id if fact_check.id else 'new'}: {e}"
        )


class FactCheckService:
    """
    Service for orchestrating the complete fact-checking workflow.
    REWRITTEN for new holistic, knowledge-first, classification-first approach.
    """

    def __init__(self, gemini_api_key):
        self.gemini = GeminiService(gemini_api_key)

    def _auto_publish(self, content_obj, fact_check_status, verification_status):
        """
        [NEW HELPER FUNCTION]
        Used for 'personal' or 'no_claims' content.
        This saves a simple FactCheck record AND updates the content's verification_status,
        bypassing the dashboard review flow.
        """
        fact_check = FactCheck(
            extracted_text="",
            claims_detected=[],
            verification_results=[],
            sources=[],
            status=fact_check_status,  # 'personal' or 'no_claims'
            verified_at=datetime.now(timezone.utc),
        )

        if isinstance(content_obj, Post):
            fact_check.post_id = content_obj.id
        elif isinstance(content_obj, Reel):
            fact_check.reel_id = content_obj.id

        # Update the main content object itself
        content_obj.verification_status = (
            verification_status  # 'not_applicable' or 'verified'
        )

        # [!!! CHANGE !!!] Set processing status to 'complete'
        content_obj.processing_status = "complete"

        db.session.add(fact_check)
        # db.session.commit() will be called by the main function
        # Cache invalidation will happen after commit in the calling function

        logger.info(
            f"[FACT-CHECK V2] Auto-publishing content {content_obj.id}. Status: {verification_status}"
        )

        return {
            "success": True,
            "status": fact_check_status,
            "message": f"Content auto-published with status: {verification_status}",
            "fact_check": fact_check.to_dict(),
            "_fact_check_obj": fact_check,  # Return fact_check object for cache invalidation
            "_content_obj": content_obj,  # Return content object for cache invalidation
        }

    def fact_check_post(self, post_id, processing_token=None):
        """
        Complete fact-checking workflow for an image post (New Workflow)

        Args:
            post_id (int): ID of the post to fact-check
            processing_token (str, optional): Pre-processing cache token for reusing extracted content
        """
        import time

        extraction_start_time = time.time()

        post = Post.query.get(post_id)
        if not post:
            return {"success": False, "error": "Post not found"}

        try:
            # ─── REDIS FLOW: Cache Lookup ─── Check Redis for pre-extracted content (smart retry: 3 attempts, 1.5s delay)
            extracted_text = None
            cache_hit = False

            if processing_token:
                logger.info(
                    f"[FACT-CHECK V2] POST {post_id}: Checking Redis cache for pre-extracted content..."
                )
                logger.debug(f"[CACHE CHECK] Token: {processing_token}")

                try:
                    import json

                    redis_client = get_redis_client()
                    redis_key = processing_token_cache_key(processing_token)

                    max_retries = 3
                    retry_delay = 1.5

                    for attempt in range(max_retries):
                        cached_data_str = redis_client.get(redis_key)

                        if cached_data_str:
                            cached_data = json.loads(cached_data_str)
                            extracted_text = cached_data.get("extracted_content", "")
                            cache_hit = True
                            cache_duration = time.time() - extraction_start_time

                            logger.info(
                                "✅ [CACHE HIT] Pre-extracted content found in Redis!"
                            )
                            if attempt > 0:
                                logger.info(
                                    f"   🎯 SUCCESS after {attempt + 1} attempt(s) - Smart retry worked!"
                                )
                            logger.debug(f"   Key: {redis_key}")
                            logger.debug(
                                f"   Extracted text length: {len(extracted_text)} chars"
                            )
                            logger.info(
                                "   ⏩ SKIPPED OCR processing - SAVED 5-10 seconds!"
                            )
                            logger.debug(f"   Cache lookup time: {cache_duration:.2f}s")
                            break
                        else:
                            if attempt < max_retries - 1:
                                logger.info(
                                    f"⏳ [CACHE MISS - RETRY {attempt + 1}/{max_retries}] Waiting {retry_delay}s for background task..."
                                )
                                time.sleep(retry_delay)
                            else:
                                logger.warning(
                                    f"⚠️  [CACHE MISS - FINAL] Cache not ready after {max_retries} attempts"
                                )
                                logger.debug(f"   Key checked: {redis_key}")
                                logger.info("   Will proceed with fresh extraction")

                except Exception as cache_err:
                    logger.error(
                        f"⚠️  [CACHE ERROR] Failed to check Redis cache: {cache_err}"
                    )
                    # Continue with extraction if cache check fails

            # Get full image path (needed for both cache hit and miss)
            image_filename = post.image_url.split("/")[-1]
            from flask import current_app

            image_path = os.path.join(
                current_app.config["UPLOAD_FOLDER"], "images", image_filename
            )

            if not os.path.exists(image_path):
                logger.error(f"[FACT-CHECK ERROR] Image file not found: {image_path}")
                post.processing_status = "error"
                db.session.commit()
                return {"success": False, "error": "Image file not found"}

            if not cache_hit:
                # ─── DATABASE FLOW ─── Update post processing status before extraction
                post.processing_status = "extracting_content"
                db.session.commit()

                logger.info(
                    f"[FACT-CHECK V2] POST {post_id}: Extracting text from image..."
                )
                if not processing_token:
                    logger.debug("   Reason: No pre-processing token provided")

                # ─── GEMINI API FLOW: Step 1/4 ─── Extract text from image using Gemini Vision API
                extraction_result = self.gemini.extract_text_from_image(image_path)

                if not extraction_result["success"]:
                    post.processing_status = "error"
                    db.session.commit()
                    return {
                        "success": False,
                        "error": extraction_result.get(
                            "error", "Text extraction failed"
                        ),
                    }

                extracted_text = extraction_result.get("extracted_text", "")
                extraction_duration = time.time() - extraction_start_time
                logger.info(f"   Extraction completed in {extraction_duration:.2f}s")

            # ─── GEMINI API FLOW: Step 4/4 ─── Security check: Verify caption matches image content (prevents context mismatch attacks)
            if self.gemini._should_check_relevance(post.caption, extracted_text):
                logger.info(
                    f"[FACT-CHECK V2] POST {post_id}: Checking content-caption relevance..."
                )
                relevance_check = self.gemini.verify_content_caption_relevance(
                    media_path=image_path,
                    media_type="image",
                    caption=post.caption,
                    extracted_text=extracted_text,
                )

                # If high/medium risk mismatch detected
                if (
                    relevance_check["risk_level"] in ["high", "medium"]
                    and not relevance_check["relevant"]
                ):
                    logger.warning(
                        f"⚠️  [FACT-CHECK V2] POST {post_id}: CONTEXT MISMATCH DETECTED!"
                    )
                    logger.warning(f"    Type: {relevance_check['mismatch_type']}")
                    logger.warning(f"    Risk: {relevance_check['risk_level']}")
                    logger.warning(f"    Reason: {relevance_check['explanation']}")

                    # Create special fact-check record
                    fact_check = FactCheck(
                        post_id=post_id,
                        extracted_text=extracted_text,
                        status="context_mismatch",  # New status
                        verification_results=[
                            {
                                "issue": "Content-Caption Mismatch",
                                "severity": relevance_check["risk_level"],
                                "explanation": relevance_check["explanation"],
                                "mismatch_type": relevance_check["mismatch_type"],
                                "confidence": relevance_check["confidence"],
                            }
                        ],
                        claims_detected=[],
                        sources=[],
                        edit_suggestions=[],
                        verified_at=datetime.now(timezone.utc),
                    )
                    db.session.add(fact_check)

                    # Mark post for review - flagged status
                    post.verification_status = "flagged"
                    post.processing_status = "complete"
                    db.session.commit()

                    return {
                        "success": True,
                        "status": "context_mismatch",
                        "message": "Content and caption mismatch detected - flagged for review",
                        "requires_review": True,
                    }

            # --- New Workflow Step 1: Check for no text ---
            if not extracted_text and not post.caption:
                logger.info(
                    f"[FACT-CHECK V2] POST {post_id}: No text found. Auto-publishing as 'no_claims'."
                )
                result = self._auto_publish(post, "no_claims", "not_applicable")
                db.session.commit()  # This commit saves the _auto_publish changes

                # Invalidate caches after commit
                if "_fact_check_obj" in result and "_content_obj" in result:
                    _invalidate_fact_check_cache(
                        result["_fact_check_obj"], result["_content_obj"]
                    )

                return result

            # [STEP 2] CONTENT CLASSIFICATION
            # Classify content nature using dedicated classification service
            post.processing_status = "classifying_nature"
            db.session.commit()

            logger.info(
                f"[FACT-CHECK V2] POST {post_id}: Classifying content nature..."
            )

            classification = self.gemini.classify_content_nature(
                caption=post.caption, extracted_text=extracted_text
            )

            if not classification.get("success"):
                post.processing_status = "error"
                db.session.commit()
                return {
                    "success": False,
                    "error": classification.get("error", "Classification failed"),
                }

            # Handle personal content - auto-publish without verification
            if classification.get("nature") == "personal":
                logger.info(
                    f"[FACT-CHECK V2] POST {post_id}: Content is 'personal'. Auto-publishing (skipping verification)."
                )
                result = self._auto_publish(post, "personal", "not_applicable")
                db.session.commit()  # This commit saves the _auto_publish changes

                # Invalidate caches after commit
                if "_fact_check_obj" in result and "_content_obj" in result:
                    _invalidate_fact_check_cache(
                        result["_fact_check_obj"], result["_content_obj"]
                    )

                return result

            # [STEP 3] HOLISTIC VERIFICATION
            # Content is factual - proceed with fact-checking
            logger.info(
                f"[FACT-CHECK V2] POST {post_id}: Content is 'factual'. Starting holistic verification..."
            )

            post.processing_status = "verifying_facts"
            db.session.commit()

            # Create the full text to be analyzed
            full_text = f"{extracted_text}\n{post.caption or ''}".strip()

            # Call holistic verification (content already classified as factual)
            verification = self.gemini.verify_holistic_content(full_text)

            if not verification["success"]:
                post.processing_status = "error"
                db.session.commit()
                return {
                    "success": False,
                    "error": verification.get("error", "Holistic verification failed"),
                }

            # [STEP 4] Save final results and mark 'complete'
            fact_check = FactCheck(
                post_id=post_id,
                extracted_text=extracted_text,
                claims_detected=verification.get("claims", []),
                verification_results=verification.get("verification_results", []),
                sources=verification.get("sources", []),
                status=verification.get("status", "unverified"),
                edit_suggestions=verification.get("edit_suggestions", []),
                verified_at=datetime.now(timezone.utc),
            )
            db.session.add(fact_check)

            # Mark processing as complete
            post.processing_status = "complete"

            # [--- FIX 2: "Pending" Bug Fix ---]
            # We now update the post's verification_status with the final result.
            # This fixes the bug where posts were stuck in "pending".
            post.verification_status = fact_check.status
            # [--- End of Bug Fix ---]

            db.session.commit()

            # Invalidate caches after commit
            _invalidate_fact_check_cache(fact_check, post)

            logger.info(
                f"[FACT-CHECK V2] POST {post_id}: Factual verification saved. Status: {fact_check.status}."
            )

            return {
                "success": True,
                "status": fact_check.status,
                "fact_check": fact_check.to_dict(),
                "message": f"Fact-check complete: {fact_check.status}.",
            }

        except Exception as e:
            db.session.rollback()
            # Try to mark post as error
            try:
                post.processing_status = "error"
                db.session.commit()
            except Exception as db_err:
                logger.debug(f"Failed to update post status to error: {db_err}")
            logger.error(f"[FACT-CHECK V2] EXCEPTION: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e)}

    def fact_check_reel(self, reel_id, processing_token=None):
        """
        Complete fact-checking workflow for a video reel (New Workflow)

        Args:
            reel_id (int): ID of the reel to fact-check
            processing_token (str, optional): Pre-processing cache token for reusing extracted content
        """
        import time

        extraction_start_time = time.time()

        reel = Reel.query.get(reel_id)
        if not reel:
            return {"success": False, "error": "Reel not found"}

        try:
            # [!!! STEP 1 !!!] Check Redis cache first (NEW OPTIMIZATION with SMART RETRY)
            transcript = None
            cache_hit = False

            if processing_token:
                logger.info(
                    f"[FACT-CHECK V2] REEL {reel_id}: Checking Redis cache for pre-extracted content..."
                )
                logger.debug(f"[CACHE CHECK] Token: {processing_token}")

                try:
                    import json

                    redis_client = get_redis_client()
                    redis_key = processing_token_cache_key(processing_token)

                    # SMART RETRY LOGIC: If cache miss, wait for background task to complete
                    max_retries = 3
                    retry_delay = 1.5  # seconds

                    for attempt in range(max_retries):
                        cached_data_str = redis_client.get(redis_key)

                        if cached_data_str:
                            cached_data = json.loads(cached_data_str)
                            transcript = cached_data.get("extracted_content", "")
                            cache_hit = True
                            cache_duration = time.time() - extraction_start_time

                            logger.info(
                                "✅ [CACHE HIT] Pre-extracted content found in Redis!"
                            )
                            if attempt > 0:
                                logger.info(
                                    f"   🎯 SUCCESS after {attempt + 1} attempt(s) - Smart retry worked!"
                                )
                            logger.debug(f"   Key: {redis_key}")
                            logger.debug(
                                f"   Transcript length: {len(transcript)} chars"
                            )
                            logger.info(
                                "   ⏩ SKIPPED video re-encoding/upload - SAVED 10-15 seconds!"
                            )
                            logger.debug(f"   Cache lookup time: {cache_duration:.2f}s")
                            break
                        else:
                            if attempt < max_retries - 1:
                                logger.info(
                                    f"⏳ [CACHE MISS - RETRY {attempt + 1}/{max_retries}] Waiting {retry_delay}s for background task..."
                                )
                                time.sleep(retry_delay)
                            else:
                                logger.warning(
                                    f"⚠️  [CACHE MISS - FINAL] Cache not ready after {max_retries} attempts"
                                )
                                logger.debug(f"   Key checked: {redis_key}")
                                logger.info("   Will proceed with fresh extraction")

                except Exception as cache_err:
                    logger.error(
                        f"⚠️  [CACHE ERROR] Failed to check Redis cache: {cache_err}"
                    )
                    # Continue with extraction if cache check fails

            # Get full video path (needed for both cache hit and miss)
            video_filename = reel.video_url.split("/")[-1]
            from flask import current_app

            video_path = os.path.join(
                current_app.config["UPLOAD_FOLDER"], "videos", video_filename
            )

            if not os.path.exists(video_path):
                reel.processing_status = "error"
                db.session.commit()
                return {"success": False, "error": "Video file not found"}

            # If no cache hit, extract from video
            if not cache_hit:
                # Update status to 'extracting_content'
                reel.processing_status = "extracting_content"
                db.session.commit()

                logger.info(
                    f"[FACT-CHECK V2] REEL {reel_id}: Extracting speech from video..."
                )
                if not processing_token:
                    logger.debug("   Reason: No pre-processing token provided")

                extraction_result = self.gemini.extract_speech_from_video_file(
                    video_path
                )

                if not extraction_result["success"]:
                    reel.processing_status = "error"
                    db.session.commit()
                    return {
                        "success": False,
                        "error": extraction_result.get(
                            "error", "Speech extraction failed"
                        ),
                    }

                transcript = extraction_result.get("transcript", "")
                extraction_duration = time.time() - extraction_start_time
                logger.info(f"   Extraction completed in {extraction_duration:.2f}s")

            # [!!! SECURITY CHECK !!!] Content-Caption Relevance (before combining)
            if self.gemini._should_check_relevance(reel.caption, transcript):
                logger.info(
                    f"[FACT-CHECK V2] REEL {reel_id}: Checking content-caption relevance..."
                )
                relevance_check = self.gemini.verify_content_caption_relevance(
                    media_path=video_path,
                    media_type="video",
                    caption=reel.caption,
                    extracted_text=transcript,
                )

                # If high/medium risk mismatch detected
                if (
                    relevance_check["risk_level"] in ["high", "medium"]
                    and not relevance_check["relevant"]
                ):
                    logger.warning(
                        f"⚠️  [FACT-CHECK V2] REEL {reel_id}: CONTEXT MISMATCH DETECTED!"
                    )
                    logger.warning(f"    Type: {relevance_check['mismatch_type']}")
                    logger.warning(f"    Risk: {relevance_check['risk_level']}")
                    logger.warning(f"    Reason: {relevance_check['explanation']}")

                    # Create special fact-check record
                    fact_check = FactCheck(
                        reel_id=reel_id,
                        extracted_text=transcript,
                        status="context_mismatch",  # New status
                        verification_results=[
                            {
                                "issue": "Content-Caption Mismatch",
                                "severity": relevance_check["risk_level"],
                                "explanation": relevance_check["explanation"],
                                "mismatch_type": relevance_check["mismatch_type"],
                                "confidence": relevance_check["confidence"],
                            }
                        ],
                        claims_detected=[],
                        sources=[],
                        edit_suggestions=[],
                        verified_at=datetime.now(timezone.utc),
                    )
                    db.session.add(fact_check)

                    # Mark reel for review - flagged status
                    reel.verification_status = "flagged"
                    reel.processing_status = "complete"
                    db.session.commit()

                    return {
                        "success": True,
                        "status": "context_mismatch",
                        "message": "Content and caption mismatch detected - flagged for review",
                        "requires_review": True,
                    }

            # --- New Workflow Step 1: Check for no text ---
            if not transcript and not reel.caption:
                logger.info(
                    f"[FACT-CHECK V2] REEL {reel_id}: No text/speech. Auto-publishing as 'no_claims'."
                )
                result = self._auto_publish(reel, "no_claims", "not_applicable")
                db.session.commit()
                return result

            # [STEP 2] CONTENT CLASSIFICATION
            # Classify content nature using dedicated classification service
            reel.processing_status = "classifying_nature"
            db.session.commit()

            logger.info(
                f"[FACT-CHECK V2] REEL {reel_id}: Classifying content nature..."
            )

            classification = self.gemini.classify_content_nature(
                caption=reel.caption, extracted_text=transcript
            )

            if not classification.get("success"):
                reel.processing_status = "error"
                db.session.commit()
                return {
                    "success": False,
                    "error": classification.get("error", "Classification failed"),
                }

            # Handle personal content - auto-publish without verification
            if classification.get("nature") == "personal":
                logger.info(
                    f"[FACT-CHECK V2] REEL {reel_id}: Content is 'personal'. Auto-publishing (skipping verification)."
                )
                result = self._auto_publish(reel, "personal", "not_applicable")
                db.session.commit()

                # Invalidate caches after commit
                if "_fact_check_obj" in result and "_content_obj" in result:
                    _invalidate_fact_check_cache(
                        result["_fact_check_obj"], result["_content_obj"]
                    )

                return result

            # [STEP 3] HOLISTIC VERIFICATION
            # Content is factual - proceed with fact-checking
            logger.info(
                f"[FACT-CHECK V2] REEL {reel_id}: Content is 'factual'. Starting holistic verification..."
            )

            reel.processing_status = "verifying_facts"
            db.session.commit()

            # Create the full text to be analyzed
            full_text = f"{transcript}\n{reel.caption or ''}".strip()

            # Call holistic verification (content already classified as factual)
            verification = self.gemini.verify_holistic_content(full_text)

            if not verification["success"]:
                reel.processing_status = "error"
                db.session.commit()
                return {
                    "success": False,
                    "error": verification.get("error", "Holistic verification failed"),
                }

            # [STEP 4] Save final results and mark 'complete'
            fact_check = FactCheck(
                reel_id=reel_id,
                extracted_text=transcript,
                claims_detected=verification.get("claims", []),
                verification_results=verification.get("verification_results", []),
                sources=verification.get("sources", []),
                status=verification.get("status", "unverified"),
                edit_suggestions=verification.get("edit_suggestions", []),
                verified_at=datetime.now(timezone.utc),
            )
            db.session.add(fact_check)

            # Mark processing as complete
            reel.processing_status = "complete"

            # [--- FIX 2: "Pending" Bug Fix ---]
            # We now update the reel's verification_status with the final result.
            # This fixes the bug where reels were stuck in "pending".
            reel.verification_status = fact_check.status
            # [--- End of Bug Fix ---]

            db.session.commit()

            # Invalidate caches after commit
            _invalidate_fact_check_cache(fact_check, reel)

            logger.info(
                f"[FACT-CHECK V2] REEL {reel_id}: Factual verification saved. Status: {fact_check.status}."
            )

            return {
                "success": True,
                "status": fact_check.status,
                "fact_check": fact_check.to_dict(),
                "message": f"Fact-check complete: {fact_check.status}.",
            }

        except Exception as e:
            db.session.rollback()
            # Try to mark reel as error
            try:
                reel.processing_status = "error"
                db.session.commit()
            except Exception as db_err:
                logger.debug(f"Failed to update reel status to error: {db_err}")
            logger.error(f"[FACT-CHECK V2] EXCEPTION: {str(e)}", exc_info=True)
            return {"success": False, "error": str(e)}
