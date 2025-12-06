"""
Backfill embeddings for existing posts and reels
Run this script once to generate embeddings for all existing content
"""

import json
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

# Add the app directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Load environment variables
load_dotenv()


def backfill_embeddings():
    """Generate embeddings for all existing posts and reels that don't have them"""
    from app import create_app, db
    from app.models import FactCheck, Post, Reel
    from app.services.embedding_service import EmbeddingService

    print("\n" + "=" * 80)
    print("BACKFILL EMBEDDINGS FOR EXISTING CONTENT")
    print("=" * 80)

    # Create Flask app context
    app = create_app()

    with app.app_context():
        # Initialize embedding service
        gemini_api_key = app.config.get("GEMINI_API_KEY")
        if not gemini_api_key:
            print("\n❌ ERROR: GEMINI_API_KEY not found in config")
            return

        print("\n✅ API key found")

        try:
            embedding_service = EmbeddingService(api_key=gemini_api_key)
            embedding_model_name = getattr(
                embedding_service, "model_name", "gemini-embedding-001"
            )
            print(f"✅ EmbeddingService initialized with model: {embedding_model_name}")
        except Exception as e:
            print(f"\n❌ Failed to initialize EmbeddingService: {e}")
            return

        # Get all posts without embeddings
        posts_without_embeddings = Post.query.filter(Post.embedding.is_(None)).all()

        # Get all reels without embeddings
        reels_without_embeddings = Reel.query.filter(Reel.embedding.is_(None)).all()

        total_posts = len(posts_without_embeddings)
        total_reels = len(reels_without_embeddings)
        total_items = total_posts + total_reels

        print("\n📊 Found:")
        print(f"   - {total_posts} posts without embeddings")
        print(f"   - {total_reels} reels without embeddings")
        print(f"   - {total_items} total items to process")

        if total_items == 0:
            print("\n✅ All content already has embeddings!")
            return

        # Ask for confirmation
        response = input(
            f"\nProceed with generating embeddings for {total_items} items? (y/n): "
        )
        if response.lower() != "y":
            print("❌ Cancelled")
            return

        print(f"\n{'=' * 80}")
        print("PROCESSING POSTS")
        print("=" * 80)

        posts_success = 0
        posts_failed = 0
        posts_skipped = 0

        for idx, post in enumerate(posts_without_embeddings, 1):
            print(f"\n[{idx}/{total_posts}] Processing post #{post.id}...")

            try:
                fact_check = (
                    FactCheck.query.filter_by(post_id=post.id)
                    .order_by(FactCheck.created_at.desc())
                    .first()
                )

                # Generate image description for visual search
                image_description = None
                if post.image_url:
                    try:
                        image_path = os.path.join(
                            app.root_path, post.image_url.lstrip("/")
                        )
                        if os.path.exists(image_path):
                            print("   🖼️  Generating image description...")
                            image_description = (
                                embedding_service.generate_image_description(image_path)
                            )
                            if image_description:
                                print(f"   ✅ Image: {image_description[:60]}...")
                    except Exception as img_err:
                        print(f"   ⚠️  Image description failed: {img_err}")

                document_text = embedding_service.build_embedding_document(
                    "post", post, fact_check, image_description=image_description
                )

                if not document_text:
                    print("   ⚠️  Skipped: No descriptive content")
                    posts_skipped += 1
                    continue

                print(f"   Document length: {len(document_text)} chars")

                print("   Generating embedding...")
                embedding = embedding_service.generate_content_embedding(document_text)

                if not embedding or len(embedding) == 0:
                    print("   ❌ Failed: Empty embedding returned")
                    posts_failed += 1
                    continue

                post.embedding = json.dumps(embedding)
                post.embedding_model = embedding_model_name
                post.embedding_task_type = "retrieval_document"
                post.embedding_updated_at = datetime.now(timezone.utc)

                db.session.commit()

                print(f"   ✅ Success: {len(embedding)} dimensions")
                posts_success += 1

            except Exception as e:
                print(f"   ❌ Error: {e}")
                posts_failed += 1
                db.session.rollback()

        print(f"\n{'=' * 80}")
        print("PROCESSING REELS")
        print("=" * 80)

        reels_success = 0
        reels_failed = 0
        reels_skipped = 0

        for idx, reel in enumerate(reels_without_embeddings, 1):
            print(f"\n[{idx}/{total_reels}] Processing reel #{reel.id}...")

            try:
                fact_check = (
                    FactCheck.query.filter_by(reel_id=reel.id)
                    .order_by(FactCheck.created_at.desc())
                    .first()
                )

                # Generate thumbnail description for visual search (if thumbnail exists)
                image_description = None
                if hasattr(reel, "thumbnail_url") and reel.thumbnail_url:
                    try:
                        thumbnail_path = os.path.join(
                            app.root_path, reel.thumbnail_url.lstrip("/")
                        )
                        if os.path.exists(thumbnail_path):
                            print("   🖼️  Generating thumbnail description...")
                            image_description = (
                                embedding_service.generate_image_description(
                                    thumbnail_path
                                )
                            )
                            if image_description:
                                print(f"   ✅ Thumbnail: {image_description[:60]}...")
                    except Exception as thumb_err:
                        print(f"   ⚠️  Thumbnail description failed: {thumb_err}")

                document_text = embedding_service.build_embedding_document(
                    "reel", reel, fact_check, image_description=image_description
                )

                if not document_text:
                    print("   ⚠️  Skipped: No descriptive content")
                    reels_skipped += 1
                    continue

                print(f"   Document length: {len(document_text)} chars")

                print("   Generating embedding...")
                embedding = embedding_service.generate_content_embedding(document_text)

                if not embedding or len(embedding) == 0:
                    print("   ❌ Failed: Empty embedding returned")
                    reels_failed += 1
                    continue

                # Save to database
                reel.embedding = json.dumps(embedding)
                reel.embedding_model = embedding_model_name
                reel.embedding_task_type = "retrieval_document"
                reel.embedding_updated_at = datetime.now(timezone.utc)

                db.session.commit()

                print(f"   ✅ Success: {len(embedding)} dimensions")
                reels_success += 1

            except Exception as e:
                print(f"   ❌ Error: {e}")
                reels_failed += 1
                db.session.rollback()

        print(f"\n{'=' * 80}")
        print("SUMMARY")
        print("=" * 80)
        print("\nPosts:")
        print(f"   ✅ Success: {posts_success}")
        print(f"   ❌ Failed: {posts_failed}")
        print(f"   ⚠️  Skipped: {posts_skipped}")

        print("\nReels:")
        print(f"   ✅ Success: {reels_success}")
        print(f"   ❌ Failed: {reels_failed}")
        print(f"   ⚠️  Skipped: {reels_skipped}")

        print("\nTotal:")
        print(f"   ✅ Success: {posts_success + reels_success}")
        print(f"   ❌ Failed: {posts_failed + reels_failed}")
        print(f"   ⚠️  Skipped: {posts_skipped + reels_skipped}")

        print(f"\n{'=' * 80}")
        print("BACKFILL COMPLETE")
        print("=" * 80)


if __name__ == "__main__":
    backfill_embeddings()
