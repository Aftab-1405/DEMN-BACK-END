"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. SSE FLOW: Step 1/3 → subscribe_to_user() - Redis pub/sub subscription setup
  2. SSE FLOW: Step 2/3 → listen_to_notifications() - Event generator with heartbeat
  3. SSE FLOW: Step 3/3 → publish_notification() - Redis pub/sub publish to channel
═══════════════════════════════════════════════════════════
"""

import json
import logging

logger = logging.getLogger(__name__)


class NotificationService:
    """Service for publishing and subscribing to real-time notifications via Redis"""

    def __init__(self):
        self._redis_client = None
        self.pubsub = None

    def init_app(self, app):
        """Initialize Redis connection from centralized manager"""
        from app.utils.redis_manager import get_app_redis_client

        self._redis_client = get_app_redis_client()
        logger.info(
            "[NOTIFICATION SERVICE] Initialized Redis pub/sub using connection pool"
        )

    @property
    def redis_client(self):
        """Get Redis client, using centralized pool if init_app not called"""
        if self._redis_client is None:
            from app.utils.redis_manager import get_redis_client_for_celery

            self._redis_client = get_redis_client_for_celery("app")
        return self._redis_client

    def publish_notification(self, user_id, notification_data):
        # ─── SSE FLOW: Step 3/3 ─── Publish JSON message to Redis channel for real-time delivery
        if not self.redis_client:
            logger.error("[NOTIFICATION SERVICE] Redis client not initialized")
            return

        channel = f"notifications:user:{user_id}"
        try:
            message = json.dumps(notification_data)
            self.redis_client.publish(channel, message)
            logger.debug(
                f"[NOTIFICATION SERVICE] Published to {channel}: {notification_data.get('type')}"
            )
        except Exception as e:
            logger.error(f"[NOTIFICATION SERVICE] Failed to publish notification: {e}")

    def subscribe_to_user(self, user_id):
        # ─── SSE FLOW: Step 1/3 ─── Create Redis pub/sub subscription to user's notification channel
        if not self.redis_client:
            logger.error("[NOTIFICATION SERVICE] Redis client not initialized")
            return None

        channel = f"notifications:user:{user_id}"
        pubsub = self.redis_client.pubsub()
        pubsub.subscribe(channel)
        logger.debug(f"[NOTIFICATION SERVICE] Subscribed to {channel}")
        return pubsub

    def listen_to_notifications(self, pubsub):
        # ─── SSE FLOW: Step 2/3 ─── Generator yields notifications from Redis pub/sub (blocking) with periodic heartbeats
        # Use get_message() with 30s timeout for heartbeats - blocks for up to 30s waiting for messages
        # This is more efficient than 1s polling: blocks properly and only polls every 30s for heartbeats
        heartbeat_timeout = (
            30.0  # Send heartbeat every 30 seconds to keep SSE connection alive
        )

        try:
            while True:
                # Block for up to 30 seconds waiting for a message
                # If no message arrives, returns None (used for heartbeat)
                message = pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=heartbeat_timeout
                )

                if message and message["type"] == "message":
                    try:
                        data = json.loads(message["data"])
                        yield data
                    except json.JSONDecodeError as e:
                        logger.error(
                            f"[NOTIFICATION SERVICE] Failed to decode message: {e}"
                        )
                else:
                    # No message received within timeout - yield None for heartbeat
                    yield None

        except GeneratorExit:
            logger.debug(
                "[NOTIFICATION SERVICE] Client disconnected from notification stream"
            )
            pubsub.unsubscribe()
            pubsub.close()
        except Exception as e:
            logger.error(f"[NOTIFICATION SERVICE] Error in notification stream: {e}")
            pubsub.unsubscribe()
            pubsub.close()


# Global notification service instance
notification_service = NotificationService()


def get_notification_service():
    """Get the global notification service instance"""
    return notification_service
