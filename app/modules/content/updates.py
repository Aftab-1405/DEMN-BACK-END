"""
Content Update Service with Redis pub/sub for real-time content updates

This service broadcasts real-time updates for posts and reels when their state changes
(likes, comments, verification status, etc.) so all users viewing the content can
see updates instantly.
"""

import json
import logging

logger = logging.getLogger(__name__)


class ContentUpdateService:
    """Service for broadcasting real-time content updates via Redis pub/sub"""

    def __init__(self):
        self._redis_client = None

    def init_app(self, app):
        """Initialize Redis connection from centralized manager"""
        from app.utils.redis_manager import get_app_redis_client

        self._redis_client = get_app_redis_client()
        logger.info(
            "[CONTENT UPDATE SERVICE] Initialized Redis pub/sub using connection pool"
        )

    @property
    def redis_client(self):
        """Get Redis client, using centralized pool if init_app not called"""
        if self._redis_client is None:
            from app.utils.redis_manager import get_redis_client_for_celery

            self._redis_client = get_redis_client_for_celery("app")
        return self._redis_client

    def publish_content_update(self, content_type, content_id, update_data):
        """
        Publish a content update event that all viewers can receive

        Args:
            content_type (str): 'post' or 'reel'
            content_id (int): ID of the post or reel
            update_data (dict): Data to broadcast (e.g., likes_count, comments_count)
        """
        if not self.redis_client:
            logger.error("[CONTENT UPDATE SERVICE] Redis client not initialized")
            return

        # Broadcast to a global content update channel
        channel = f"content:updates:{content_type}:{content_id}"
        try:
            message = json.dumps(
                {
                    "type": content_type,
                    "id": content_id,
                    "timestamp": update_data.get("timestamp"),
                    **update_data,
                }
            )
            self.redis_client.publish(channel, message)
            logger.debug(
                f"[CONTENT UPDATE SERVICE] Published to {channel}: {update_data}"
            )
        except Exception as e:
            logger.error(
                f"[CONTENT UPDATE SERVICE] Failed to publish content update: {e}"
            )

    def publish_like_update(
        self, content_type, content_id, likes_count, is_liked_by=None
    ):
        """
        Publish a like count update

        Args:
            content_type (str): 'post' or 'reel'
            content_id (int): ID of the post or reel
            likes_count (int): New like count
            is_liked_by (int, optional): User ID who liked/unliked
        """
        update_data = {
            "update_type": "like",
            "likes_count": likes_count,
        }
        if is_liked_by:
            update_data["actor_id"] = is_liked_by

        self.publish_content_update(content_type, content_id, update_data)

    def publish_comment_update(
        self, content_type, content_id, comments_count, comment_by=None
    ):
        """
        Publish a comment count update

        Args:
            content_type (str): 'post' or 'reel'
            content_id (int): ID of the post or reel
            comments_count (int): New comment count
            comment_by (int, optional): User ID who commented
        """
        update_data = {
            "update_type": "comment",
            "comments_count": comments_count,
        }
        if comment_by:
            update_data["actor_id"] = comment_by

        self.publish_content_update(content_type, content_id, update_data)

    def publish_verification_update(
        self, content_type, content_id, verification_status
    ):
        """
        Publish a verification status update

        Args:
            content_type (str): 'post' or 'reel'
            content_id (int): ID of the post or reel
            verification_status (str): New verification status
        """
        update_data = {
            "update_type": "verification",
            "verification_status": verification_status,
        }
        self.publish_content_update(content_type, content_id, update_data)


# Global content update service instance
content_update_service = ContentUpdateService()


def get_content_update_service():
    """Get the global content update service instance"""
    return content_update_service
