"""Celery task for generating embeddings."""

from __future__ import annotations

import json
import os
import traceback
from datetime import datetime, timezone

from celery_app import celery_app
from flask import current_app

from app.models import FactCheck, Post, Reel, db

from .base import DatabaseTask, logger, logger_print


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    max_retries=3,
    ignore_result=True,
    name="app.tasks.generate_content_embedding_task",
)
def generate_content_embedding_task(self, content_id, content_type):
    """Generate and store embeddings for posts or reels."""

    logger_print("")
    logger_print("=" * 80)
    logger_print("🔍 CELERY TASK: generate_content_embedding_task")
    logger_print(f"   Task ID: {self.request.id}")
    logger_print(f"   Content ID: {content_id}")
    logger_print(f"   Content Type: {content_type}")
    logger_print("=" * 80)
    logger_print("")

    try:
        logger_print("🔧 Step 1: Getting API key...")
        gemini_api_key = current_app.config.get("GEMINI_API_KEY")
        if not gemini_api_key:
            logger_print("❌ Gemini API key not configured")
            return {"success": False, "error": "API key not configured"}
        logger_print("✅ API key found")

        logger_print("🔧 Step 2: Importing EmbeddingService...")
        try:
            from app.services.embedding_service import EmbeddingService

            logger_print("✅ Import successful")
        except Exception as import_err:
            logger_print(f"❌ Failed to import EmbeddingService: {import_err}")
            logger_print(f"   Traceback: {traceback.format_exc()}")
            return {"success": False, "error": f"Import failed: {import_err}"}

        logger_print("🔧 Step 3: Creating EmbeddingService instance...")
        try:
            embedding_service = EmbeddingService(api_key=gemini_api_key)
            logger_print("✅ EmbeddingService initialized successfully")
        except Exception as init_err:
            logger_print(f"❌ Failed to initialize EmbeddingService: {init_err}")
            logger_print(f"   Traceback: {traceback.format_exc()}")
            return {
                "success": False,
                "error": f"Service initialization failed: {init_err}",
            }

        if content_type == "post":
            return _embed_post(content_id, embedding_service)
        if content_type == "reel":
            return _embed_reel(content_id, embedding_service)

        logger_print(f"❌ Invalid content type: {content_type}")
        return {"success": False, "error": "Invalid content type"}

    except Exception as exc:  # pragma: no cover
        logger.error(f"[EMBEDDING] Error generating embedding: {exc}", exc_info=True)
        logger_print(f"❌ Error: {exc}")
        db.session.rollback()
        return {"success": False, "error": str(exc)}


def _embed_post(content_id, embedding_service):
    post = Post.query.get(content_id)
    if not post:
        logger_print(f"❌ Post #{content_id} not found")
        return {"success": False, "error": "Post not found"}

    fact_check = (
        FactCheck.query.filter_by(post_id=post.id)
        .order_by(FactCheck.created_at.desc())
        .first()
    )

    image_description = None
    if post.image_url:
        try:
            image_path = os.path.join(current_app.root_path, post.image_url.lstrip("/"))
            if os.path.exists(image_path):
                logger_print("🖼️  Generating image description for visual search...")
                image_description = embedding_service.generate_image_description(
                    image_path
                )
                if image_description:
                    logger_print(
                        f"   ✅ Image description: {image_description[:80]}..."
                    )
                else:
                    logger_print("   ⚠️  Could not generate image description")
            else:
                logger_print(f"   ⚠️  Image file not found: {image_path}")
        except Exception as exc:  # pragma: no cover
            logger_print(f"   ⚠️  Image description failed: {exc}")

    document_text = embedding_service.build_embedding_document(
        "post", post, fact_check, image_description=image_description
    )

    if not document_text:
        logger_print(f"⚠️  Post #{content_id} has no descriptive content to embed")
        return {"success": False, "error": "No descriptive content"}

    logger_print(f"📝 Generating embedding for post #{content_id}...")
    logger_print(f"   Document length: {len(document_text)} chars")

    try:
        embedding = embedding_service.generate_content_embedding(document_text)
        logger_print(
            f"   Embedding generated: {len(embedding) if embedding else 0} dimensions"
        )
    except Exception as embed_err:
        logger_print(f"❌ Exception during embedding generation: {embed_err}")
        logger_print(f"   Traceback: {traceback.format_exc()}")
        return {
            "success": False,
            "error": f"Embedding generation exception: {embed_err}",
        }

    if not embedding:
        logger_print(
            f"❌ Failed to generate embedding for post #{content_id} (empty result)"
        )
        return {"success": False, "error": "Embedding generation failed - empty result"}

    post.embedding = json.dumps(embedding)
    post.embedding_model = embedding_service.model_name
    post.embedding_task_type = "retrieval_document"
    post.embedding_updated_at = datetime.now(timezone.utc)

    try:
        db.session.commit()
        logger_print(f"✅ Embedding generated and stored for post #{content_id}")
        logger_print(f"   Dimensions: {len(embedding)}")
        logger_print(
            f"   Embedding stored: {post.embedding[:50] if post.embedding else 'NULL'}..."
        )
        logger_print(f"   Updated at: {post.embedding_updated_at}")
    except Exception as db_err:
        logger_print(f"❌ Database commit failed: {db_err}")
        logger_print(f"   Traceback: {traceback.format_exc()}")
        db.session.rollback()
        return {"success": False, "error": f"Database commit failed: {db_err}"}

    return {
        "success": True,
        "content_id": content_id,
        "content_type": "post",
        "dimensions": len(embedding),
    }


def _embed_reel(content_id, embedding_service):
    reel = Reel.query.get(content_id)
    if not reel:
        logger_print(f"❌ Reel #{content_id} not found")
        return {"success": False, "error": "Reel not found"}

    fact_check = (
        FactCheck.query.filter_by(reel_id=reel.id)
        .order_by(FactCheck.created_at.desc())
        .first()
    )

    thumbnail_description = None
    if reel.thumbnail_url:
        try:
            thumbnail_path = os.path.join(
                current_app.root_path, reel.thumbnail_url.lstrip("/")
            )
            if os.path.exists(thumbnail_path):
                logger_print("🖼️  Generating thumbnail description for visual search...")
                thumbnail_description = embedding_service.generate_image_description(
                    thumbnail_path
                )
                if thumbnail_description:
                    logger_print(
                        f"   ✅ Thumbnail description: {thumbnail_description[:80]}..."
                    )
                else:
                    logger_print("   ⚠️  Could not generate thumbnail description")
            else:
                logger_print(f"   ⚠️  Thumbnail file not found: {thumbnail_path}")
        except Exception as exc:  # pragma: no cover
            logger_print(f"   ⚠️  Thumbnail description failed: {exc}")

    document_text = embedding_service.build_embedding_document(
        "reel", reel, fact_check, image_description=thumbnail_description
    )

    if not document_text:
        logger_print(f"⚠️  Reel #{content_id} has no descriptive content to embed")
        return {"success": False, "error": "No descriptive content"}

    logger_print(f"📝 Generating embedding for reel #{content_id}...")
    logger_print(f"   Document length: {len(document_text)} chars")

    try:
        embedding = embedding_service.generate_content_embedding(document_text)
        logger_print(
            f"   Embedding generated: {len(embedding) if embedding else 0} dimensions"
        )
    except Exception as embed_err:
        logger_print(f"❌ Exception during embedding generation: {embed_err}")
        logger_print(f"   Traceback: {traceback.format_exc()}")
        return {
            "success": False,
            "error": f"Embedding generation exception: {embed_err}",
        }

    if not embedding:
        logger_print(
            f"❌ Failed to generate embedding for reel #{content_id} (empty result)"
        )
        return {"success": False, "error": "Embedding generation failed - empty result"}

    reel.embedding = json.dumps(embedding)
    reel.embedding_model = embedding_service.model_name
    reel.embedding_task_type = "retrieval_document"
    reel.embedding_updated_at = datetime.now(timezone.utc)

    try:
        db.session.commit()
        logger_print(f"✅ Embedding generated and stored for reel #{content_id}")
        logger_print(f"   Dimensions: {len(embedding)}")
        logger_print(
            f"   Embedding stored: {reel.embedding[:50] if reel.embedding else 'NULL'}..."
        )
        logger_print(f"   Updated at: {reel.embedding_updated_at}")
    except Exception as db_err:
        logger_print(f"❌ Database commit failed: {db_err}")
        logger_print(f"   Traceback: {traceback.format_exc()}")
        db.session.rollback()
        return {"success": False, "error": f"Database commit failed: {db_err}"}

    return {
        "success": True,
        "content_id": content_id,
        "content_type": "reel",
        "dimensions": len(embedding),
    }
