import logging
import os

from flask import current_app, jsonify
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update

from app.extensions import get_rate_limit, limiter
from app.models import Comment, FactCheck, Like, Reel, User, db
from app.services.cache_invalidation_service import invalidate_cache

from .blueprint import reels_bp

logger = logging.getLogger(__name__)


@reels_bp.route("/<int:reel_id>", methods=["DELETE"])
@limiter.limit(get_rate_limit("RATELIMIT_REEL_DELETION"))
@jwt_required()
def delete_reel(reel_id):
    """Delete a reel (only the owner can delete their reel)"""
    current_user_id = int(get_jwt_identity())

    reel = Reel.query.filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    # Check if the current user is the owner of the reel
    if reel.user_id != current_user_id:
        return jsonify({"error": "Unauthorized to delete this reel"}), 403

    try:
        # Delete the video file from storage
        if reel.video_url:
            # Extract the relative path from video_url (e.g., '/static/uploads/videos/filename.mp4')
            video_path = reel.video_url.lstrip("/")
            full_path = os.path.join(current_app.root_path, video_path)

            if os.path.exists(full_path):
                os.remove(full_path)
                logger.info(f"🗑️  Deleted video file: {full_path}")

        # Delete associated fact checks
        FactCheck.query.filter_by(reel_id=reel_id).delete()

        # Delete associated likes
        Like.query.filter_by(reel_id=reel_id).delete()

        # Delete associated comments
        Comment.query.filter_by(reel_id=reel_id).delete()

        # Delete the reel itself
        db.session.delete(reel)

        # Decrement user's posts count
        db.session.execute(
            update(User)
            .where(User.id == current_user_id)
            .values(
                posts_count=func.greatest(func.coalesce(User.posts_count, 1) - 1, 0)
            )
        )

        db.session.commit()

        # Invalidate cache
        invalidate_cache(model="Reel", operation="delete", instance=reel)

        logger.info(
            f"✅ Reel #{reel_id} deleted successfully by user #{current_user_id}"
        )

        return jsonify({"message": "Reel deleted successfully"}), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"❌ Failed to delete reel #{reel_id}: {str(e)}", exc_info=True)
        return jsonify({"error": "Failed to delete reel"}), 500
