"""
Processing status service with Redis pub/sub for real-time SSE delivery of fact-checking/processing updates
"""

import json
import logging

from app.utils.cache_keys import processing_status_channel

logger = logging.getLogger(__name__)


def get_redis_client():
    """
    Get Redis client for processing status that works in both Flask and Celery contexts.
    Uses centralized connection pool from redis_manager.
    """
    from app.utils.redis_manager import get_redis_client_for_celery

    return get_redis_client_for_celery("processing_status")


def publish_processing_status(content_type, content_id, status_data):
    """
    Standalone function to publish processing status updates.
    Works in both Flask and Celery contexts by creating Redis client on-demand.

    Args:
        content_type (str): 'post' or 'reel'
        content_id (int): Content ID
        status_data (dict): Status update data
    """
    try:
        redis_client = get_redis_client()
        channel = processing_status_channel(content_type, content_id)
        message = json.dumps(status_data)
        # [FIX] Publish immediately - Redis pub/sub is already fast, but ensure no buffering
        redis_client.publish(channel, message)
        # [FIX] Force connection flush for immediate delivery (if supported by Redis client)
        # Note: redis-py doesn't have explicit flush, but publish is already immediate
        logger.debug(
            f"[SSE] Published to {channel}: {status_data.get('processing_status')}"
        )
    except Exception as e:
        logger.error(
            f"[SSE] Failed to publish status to {content_type}:{content_id}: {e}"
        )


class ProcessingStatusService:
    """Service for publishing and subscribing to processing status updates via Redis"""

    def __init__(self):
        self._redis_client = None

    def init_app(self, app):
        """Initialize Redis connection from centralized manager"""
        from app.utils.redis_manager import get_processing_status_redis_client

        self._redis_client = get_processing_status_redis_client()
        logger.info(
            "[PROCESSING STATUS SERVICE] Initialized Redis pub/sub using connection pool (DB: 2)"
        )

    @property
    def redis_client(self):
        """Get Redis client, using centralized pool if init_app not called"""
        if self._redis_client is None:
            self._redis_client = get_redis_client()
        return self._redis_client

    def publish_status_update(self, content_type, content_id, status_data):
        """
        Publish a processing status update to a content's channel

        Args:
            content_type (str): 'post' or 'reel'
            content_id (int): Content ID
            status_data (dict): Status update data
        """
        if not self.redis_client:
            logger.error("[PROCESSING STATUS SERVICE] Redis client not initialized")
            return

        channel = processing_status_channel(content_type, content_id)
        try:
            message = json.dumps(status_data)
            self.redis_client.publish(channel, message)
            logger.debug(
                f"[PROCESSING STATUS SERVICE] Published to {channel}: {status_data.get('processing_status')}"
            )
        except Exception as e:
            logger.error(f"[PROCESSING STATUS SERVICE] Failed to publish status: {e}")

    def subscribe_to_content(self, content_type, content_id):
        """
        Subscribe to a content's processing status channel

        Args:
            content_type (str): 'post' or 'reel'
            content_id (int): Content ID

        Returns:
            Redis PubSub object
        """
        if not self.redis_client:
            logger.error("[PROCESSING STATUS SERVICE] Redis client not initialized")
            return None

        channel = processing_status_channel(content_type, content_id)
        pubsub = self.redis_client.pubsub()
        pubsub.subscribe(channel)
        logger.debug(f"[PROCESSING STATUS SERVICE] Subscribed to {channel}")
        return pubsub

    def listen_to_status_updates(self, pubsub):
        """
        Generator that yields status updates from a pubsub subscription

        Args:
            pubsub: Redis PubSub object

        Yields:
            dict: Status update data
        """
        try:
            for message in pubsub.listen():
                if message["type"] == "message":
                    try:
                        data = json.loads(message["data"])
                        yield data
                    except json.JSONDecodeError as e:
                        logger.error(
                            f"[PROCESSING STATUS SERVICE] Failed to decode message: {e}"
                        )
        except GeneratorExit:
            logger.debug(
                "[PROCESSING STATUS SERVICE] Client disconnected from status stream"
            )
            pubsub.unsubscribe()
            pubsub.close()
        except Exception as e:
            logger.error(f"[PROCESSING STATUS SERVICE] Error in status stream: {e}")
            pubsub.unsubscribe()
            pubsub.close()


# Global processing status service instance
processing_status_service = ProcessingStatusService()


def get_processing_status_service():
    """Get the global processing status service instance"""
    return processing_status_service
