import logging

from flask import jsonify
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError

from app.extensions import get_rate_limit, limiter
from app.models import Like, Reel, db
from app.services.cache_invalidation_service import invalidate_cache

from .blueprint import reels_bp

logger = logging.getLogger(__name__)


@reels_bp.route("/<int:reel_id>/like", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LIKE_ACTIONS"))
@jwt_required()
def like_reel(reel_id):
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    try:
        like = Like(user_id=user_id, reel_id=reel_id)
        db.session.add(like)

        db.session.execute(
            update(Reel)
            .where(Reel.id == reel_id)
            .values(likes_count=func.coalesce(Reel.likes_count, 0) + 1)
        )
        db.session.commit()

        invalidate_cache(model="Like", operation="create", instance=like)

        try:
            from app.modules.notifications.service import create_notification

            create_notification(
                user_id=reel.user_id,
                actor_id=user_id,
                notification_type="like",
                reel_id=reel_id,
            )
        except Exception as notif_error:
            logger.error(f"Failed to create like notification: {notif_error}")

        db.session.refresh(reel)

        # Broadcast real-time content update to all viewers
        try:
            from app.modules.content.updates import get_content_update_service

            content_service = get_content_update_service()
            content_service.publish_like_update(
                content_type="reel",
                content_id=reel_id,
                likes_count=reel.likes_count,
                is_liked_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast like update: {broadcast_error}")

        return jsonify(
            {"message": "Reel liked successfully", "likes_count": reel.likes_count}
        ), 201

    except IntegrityError:
        db.session.rollback()
        db.session.refresh(reel)
        return jsonify(
            {"message": "Reel already liked", "likes_count": reel.likes_count}
        ), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to like reel {reel_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to like reel"}), 500


@reels_bp.route("/<int:reel_id>/unlike", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_LIKE_ACTIONS"))
@jwt_required()
def unlike_reel(reel_id):
    user_id = int(get_jwt_identity())
    reel = Reel.query.get(reel_id)

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    try:
        like = Like.query.filter_by(user_id=user_id, reel_id=reel_id).first()

        if not like:
            db.session.refresh(reel)
            return jsonify(
                {"message": "Reel not liked", "likes_count": reel.likes_count}
            ), 200

        db.session.delete(like)

        db.session.execute(
            update(Reel)
            .where(Reel.id == reel_id)
            .values(
                likes_count=func.greatest(func.coalesce(Reel.likes_count, 0) - 1, 0)
            )
        )
        db.session.commit()

        invalidate_cache(model="Like", operation="delete", instance=like)

        db.session.refresh(reel)

        # Broadcast real-time content update to all viewers
        try:
            from app.modules.content.updates import get_content_update_service

            content_service = get_content_update_service()
            content_service.publish_like_update(
                content_type="reel",
                content_id=reel_id,
                likes_count=reel.likes_count,
                is_liked_by=user_id,
            )
        except Exception as broadcast_error:
            logger.error(f"Failed to broadcast unlike update: {broadcast_error}")

        # Send content update to reel owner via notification system (silent notification)
        try:
            from app.modules.notifications.stream import get_notification_service

            notification_service = get_notification_service()
            # Publish silent content update directly (no DB notification needed for unlike)
            notification_service.publish_notification(
                reel.user_id,
                {
                    "type": "_content_update",  # Internal type (not displayed)
                    "reel_id": reel_id,
                    "content_update": {
                        "likes_count": reel.likes_count,
                        "comments_count": reel.comments_count,
                    },
                },
            )
        except Exception as notify_error:
            logger.error(f"Failed to send unlike content update: {notify_error}")

        return jsonify(
            {"message": "Reel unliked successfully", "likes_count": reel.likes_count}
        ), 200

    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to unlike reel {reel_id}: {e}", exc_info=True)
        return jsonify({"error": "Failed to unlike reel"}), 500
