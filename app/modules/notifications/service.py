"""Create, deduplicate and publish notifications for other features."""

import logging
from datetime import datetime, timezone
from app.models import Comment, Notification, User, db

logger = logging.getLogger(__name__)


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
        from app.modules.notifications.stream import get_notification_service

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
