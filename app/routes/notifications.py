"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. SSE FLOW: Step 1/3 → notification_stream() - Client connection, JWT auth, pub/sub subscribe
  2. SSE FLOW: Step 2/3 → listen_to_notifications() - Event generator, heartbeat, message yield
  3. SSE FLOW: Step 3/3 → publish_notification() - Redis pub/sub publish to user channel
  4. DATABASE FLOW      → CRUD operations for notification records
═══════════════════════════════════════════════════════════
"""

import json
import logging
from datetime import datetime, timezone

from app import get_rate_limit, limiter
from app.models import Comment, Notification, User, db
from flask import Blueprint, Response, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

logger = logging.getLogger(__name__)
notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.route("", methods=["GET"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_NOTIFICATIONS"))  # Limit for polling endpoint
def get_notifications():
    """Get user's notifications (paginated)"""
    user_id = int(get_jwt_identity())
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(
        max(1, request.args.get("per_page", 20, type=int)), 100
    )  # Cap at 100
    unread_only = request.args.get("unread_only", "false").lower() == "true"

    query = Notification.query.filter_by(user_id=user_id)

    if unread_only:
        query = query.filter_by(is_read=False)

    query = query.order_by(Notification.created_at.desc())

    paginated = query.paginate(page=page, per_page=per_page, error_out=False)

    return jsonify(
        {
            "notifications": [notif.to_dict() for notif in paginated.items],
            "total": paginated.total,
            "page": page,
            "per_page": per_page,
            "pages": paginated.pages,
            "has_next": paginated.has_next,
            "has_prev": paginated.has_prev,
        }
    ), 200


@notifications_bp.route("/unread-count", methods=["GET"])
@jwt_required()
@limiter.limit(
    get_rate_limit("RATELIMIT_NOTIFICATIONS")
)  # Higher limit for polling endpoint
def get_unread_count():
    """Get count of unread notifications"""
    user_id = int(get_jwt_identity())

    count = Notification.query.filter_by(user_id=user_id, is_read=False).count()

    return jsonify({"unread_count": count}), 200


@notifications_bp.route("/<int:notification_id>/read", methods=["PUT"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_NOTIFICATION_MUTATIONS"))
def mark_as_read(notification_id):
    """Mark a single notification as read"""
    user_id = int(get_jwt_identity())

    notification = Notification.query.get(notification_id)
    if not notification:
        return jsonify({"error": "Notification not found"}), 404

    if notification.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    if notification.is_read:
        return jsonify({"message": "Notification was already marked as read"}), 200

    notification.is_read = True
    db.session.commit()

    return jsonify({"message": "Notification marked as read"}), 200


@notifications_bp.route("/mark-all-read", methods=["PUT"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_NOTIFICATION_MUTATIONS"))
def mark_all_as_read():
    """Mark all notifications as read"""
    user_id = int(get_jwt_identity())

    updated_rows = Notification.query.filter_by(user_id=user_id, is_read=False).update(
        {"is_read": True}
    )

    if not updated_rows:
        return jsonify({"message": "No unread notifications"}), 200

    db.session.commit()

    return jsonify({"message": "All notifications marked as read"}), 200


@notifications_bp.route("/<int:notification_id>", methods=["DELETE"])
@jwt_required()
@limiter.limit(get_rate_limit("RATELIMIT_NOTIFICATION_MUTATIONS"))
def delete_notification(notification_id):
    """Delete a notification"""
    user_id = int(get_jwt_identity())

    notification = Notification.query.get(notification_id)
    if not notification:
        return jsonify({"error": "Notification not found"}), 404

    if notification.user_id != user_id:
        return jsonify({"error": "Unauthorized"}), 403

    db.session.delete(notification)
    db.session.commit()

    return jsonify({"message": "Notification deleted"}), 200


@notifications_bp.route("/stream", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_NOTIFICATION_STREAM"))
def notification_stream():
    # ─── SSE FLOW: Step 1/3 ─── Authenticate client via JWT query param, subscribe to Redis channel
    token = request.args.get("token")

    if not token:
        return jsonify({"error": "Missing authentication token"}), 401

    try:
        # ─── AUTH FLOW: JWT Validation ─── Decode token from query param (EventSource limitation)
        from flask_jwt_extended import decode_token

        decoded = decode_token(token)
        user_id = int(decoded["sub"])
        logger.info(f"[SSE] User {user_id} connected to notification stream")
    except Exception as e:
        logger.error(f"[SSE] Authentication failed: {e}")
        return jsonify({"error": "Invalid authentication token"}), 401

    def generate():
        # ─── SSE FLOW: Step 2/3 ─── Initialize event generator, subscribe to Redis pub/sub channel
        from app.services.notification_service import get_notification_service

        yield f"data: {json.dumps({'type': 'connected', 'message': 'Connected to notification stream'})}\n\n".encode()

        notification_service = get_notification_service()
        pubsub = notification_service.subscribe_to_user(user_id)

        if not pubsub:
            logger.error(f"[SSE] Failed to subscribe user {user_id} to notifications")
            return

        try:
            # ─── SSE FLOW: Event Loop ─── Listen to Redis pub/sub, yield SSE-formatted events or heartbeat
            for notification_data in notification_service.listen_to_notifications(
                pubsub
            ):
                if notification_data is None:
                    yield b": heartbeat\n\n"
                else:
                    sse_data = f"data: {json.dumps(notification_data)}\n\n".encode()
                    yield sse_data
        except GeneratorExit:
            logger.info(f"[SSE] User {user_id} disconnected from notification stream")
        except Exception as e:
            logger.error(f"[SSE] Error in notification stream for user {user_id}: {e}")
        finally:
            # ─── SSE FLOW: Cleanup ─── Unsubscribe from Redis channel, close pub/sub connection
            try:
                pubsub.unsubscribe()
                pubsub.close()
            except Exception as cleanup_err:
                logger.debug(f"[SSE] Error closing pubsub connection: {cleanup_err}")

    # ─── SSE FLOW: Response Setup ─── Configure SSE headers (no-cache, no-buffering) for real-time delivery
    response = Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
            "Content-Type": "text/event-stream",
        },
        direct_passthrough=True,
    )

    response.headers["Content-Encoding"] = "identity"

    return response


# Helper function to create notifications (to be used in other routes)
def create_notification(
    user_id, actor_id, notification_type, post_id=None, reel_id=None, comment_id=None
):
    """
    Create a new notification

    Args:
        user_id: ID of user who receives the notification
        actor_id: ID of user who performed the action
        notification_type: 'follow', 'like', 'comment'
        post_id: Optional post ID
        reel_id: Optional reel ID
        comment_id: Optional comment ID
    """
    # Don't create notification if user is acting on their own content
    if user_id == actor_id:
        return None

    # Check for duplicate notifications (e.g., liking same post multiple times)
    # Only keep the most recent one
    if notification_type in ["like", "comment"]:
        existing = Notification.query.filter_by(
            user_id=user_id,
            actor_id=actor_id,
            type=notification_type,
            post_id=post_id,
            reel_id=reel_id,
        ).first()

        if existing:
            # ─── DATABASE FLOW: Update Timestamp ─── Use application-side UTC timestamp to avoid stale in-memory values
            fresh_timestamp = datetime.now(timezone.utc)
            existing.created_at = fresh_timestamp
            existing.is_read = False
            db.session.commit()

            # ─── DATABASE FLOW: Refresh Object ─── Ensure SQLAlchemy object has latest database values after commit
            db.session.refresh(existing)

            # Publish updated notification to stream with fresh timestamp (override to ensure we use the fresh value)
            _publish_notification_to_stream(
                existing, override_timestamp=fresh_timestamp
            )

            return existing

    notification = Notification(
        user_id=user_id,
        actor_id=actor_id,
        type=notification_type,
        post_id=post_id,
        reel_id=reel_id,
        comment_id=comment_id,
    )

    db.session.add(notification)
    db.session.commit()

    # ─── DATABASE FLOW: Refresh Object ─── Ensure SQLAlchemy object has latest database values (including created_at from default)
    db.session.refresh(notification)

    # Publish notification to Redis for real-time SSE delivery
    _publish_notification_to_stream(notification)

    return notification


def _publish_notification_to_stream(notification, override_timestamp=None):
    # ─── SSE FLOW: Step 3/3 ─── Publish notification to Redis pub/sub channel for real-time delivery
    try:
        from app.services.notification_service import get_notification_service

        actor = User.query.get(notification.actor_id)
        if not actor:
            logger.warning(
                f"[NOTIFICATION] Actor not found for notification {notification.id}"
            )
            return

        comment_text = None
        if notification.comment_id:
            comment = Comment.query.get(notification.comment_id)
            if comment:
                comment_text = comment.text

        likes_count = None
        comments_count = None
        if notification.post_id:
            from app.models import Post

            post = Post.query.get(notification.post_id)
            if post:
                likes_count = post.likes_count
                comments_count = post.comments_count
        elif notification.reel_id:
            from app.models import Reel

            reel = Reel.query.get(notification.reel_id)
            if reel:
                likes_count = reel.likes_count
                comments_count = reel.comments_count

        # ─── TIMESTAMP FIX ─── Use override timestamp if provided, otherwise use notification.created_at, fallback to now()
        if override_timestamp:
            timestamp_to_use = override_timestamp
        elif notification.created_at:
            timestamp_to_use = notification.created_at
        else:
            timestamp_to_use = datetime.now(timezone.utc)

        # Ensure timestamp is timezone-aware UTC
        if timestamp_to_use.tzinfo is None:
            timestamp_to_use = timestamp_to_use.replace(tzinfo=timezone.utc)
        else:
            timestamp_to_use = timestamp_to_use.astimezone(timezone.utc)

        notification_data = {
            "id": notification.id,
            "type": notification.type,
            "actor": {
                "id": actor.id,
                "username": actor.username,
                "profile_picture": actor.profile_picture,
            },
            "post_id": notification.post_id,
            "reel_id": notification.reel_id,
            "comment_id": notification.comment_id,
            "comment_text": comment_text,
            "is_read": notification.is_read,
            "created_at": timestamp_to_use.isoformat().replace("+00:00", "Z"),
            "content_update": {
                "likes_count": likes_count,
                "comments_count": comments_count,
            }
            if (likes_count is not None or comments_count is not None)
            else None,
        }

        # ─── SSE FLOW: Redis Publish ─── Send notification to user's Redis channel (notifications:user:{user_id})
        notification_service = get_notification_service()
        notification_service.publish_notification(
            notification.user_id, notification_data
        )

        logger.debug(
            f"[NOTIFICATION] Published notification {notification.id} to user {notification.user_id}"
        )
    except Exception as e:
        # Don't fail the notification creation if publishing fails
        logger.error(f"[NOTIFICATION] Failed to publish notification to stream: {e}")
