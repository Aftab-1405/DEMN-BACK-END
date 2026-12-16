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

from flask import Blueprint, Response, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import get_rate_limit, limiter
from app.models import Notification, db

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
        from app.modules.notifications.stream import get_notification_service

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
