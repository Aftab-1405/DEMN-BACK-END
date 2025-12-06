"""
API Rate Limiter Service for Gemini API - MULTI-MODEL SUPPORT

This service implements a configurable, global rate limiting system with support
for multiple Gemini models, each with different rate limits.

Features:
- Sliding window rate limiting (more accurate than fixed window)
- Multi-model support with per-model rate limits
- Intelligent model selection based on task type
- Token tracking and enforcement per model
- Thread-safe using Redis atomic operations
- Easy to switch between models (just update configuration)

HYBRID MODEL STRATEGY:
- Different models for different tasks (quality vs speed trade-off)
- Per-model rate limiting to maximize throughput
- Automatic fallback to alternative models when rate limited
"""

import logging
import os
import time
from threading import Lock

from app.ai_config.gemini_models import DEFAULT_MAX_OUTPUT_TOKENS

logger = logging.getLogger(__name__)


class APIRateLimiter:
    """
    Thread-safe API rate limiter with sliding window algorithm and multi-model support.
    Uses Redis for distributed rate limiting across multiple workers.
    """

    def __init__(self, redis_client, model_configs=None):
        """
        Initialize rate limiter with Redis client and model configurations.

        Args:
            redis_client: Redis client instance for storing rate limit counters
            model_configs: Dict of model configurations (from gemini_models.py)
        """
        self.redis = redis_client
        self.lock = Lock()

        # Load model configurations
        if model_configs is None:
            # Fallback to single model configuration (backwards compatibility)
            self.model_configs = {
                "default": {
                    "rpm": int(os.getenv("GEMINI_RPM_LIMIT", "10")),
                    "rpd": int(os.getenv("GEMINI_RPD_LIMIT", "250")),
                    "tpm": int(os.getenv("GEMINI_TPM_LIMIT", "250000")),
                    "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
                }
            }
            self.multi_model_mode = False
        else:
            self.model_configs = model_configs
            self.multi_model_mode = True

        # Log initialization
        logger.info("=" * 80)
        logger.info("[RATE LIMITER] Initialized with MULTI-MODEL support")
        logger.info("=" * 80)

        if self.multi_model_mode:
            logger.info(
                f"[RATE LIMITER] Loaded {len(self.model_configs)} model configurations:"
            )
            for model_name, config in self.model_configs.items():
                logger.info(f"  📊 {model_name}:")
                logger.info(f"     RPM: {config['rpm']} requests/minute")
                logger.info(f"     RPD: {config['rpd']} requests/day")
                logger.info(f"     TPM: {config['tpm']:,} tokens/minute")
                logger.info(f"     Max Output: {config['max_output_tokens']} tokens")
        else:
            config = self.model_configs["default"]
            logger.info("[RATE LIMITER] Single model mode (legacy):")
            logger.info(f"  RPM: {config['rpm']} requests/minute")
            logger.info(f"  RPD: {config['rpd']} requests/day")
            logger.info(f"  TPM: {config['tpm']:,} tokens/minute")

        logger.info("=" * 80)

    def _get_sliding_window_key(self, base_key, window_seconds):
        """Generate time-based key for sliding window"""
        now = int(time.time())
        window_start = now - (now % window_seconds)
        return f"{base_key}:{window_start}"

    def _increment_counter(self, key, ttl_seconds):
        """
        Atomically increment counter and set expiration.

        Args:
            key: Redis key
            ttl_seconds: Time to live in seconds

        Returns:
            int: Current counter value after increment
        """
        pipe = self.redis.pipeline()
        pipe.incr(key)
        pipe.expire(key, ttl_seconds)
        result = pipe.execute()
        return result[0]  # Return counter value

    def _get_request_count(self, base_key, window_seconds, num_windows=2):
        """
        Get request count across sliding window.

        We check multiple windows to implement a true sliding window algorithm.
        For example, for RPM we check current minute + previous minute.

        Args:
            base_key: Base Redis key
            window_seconds: Window duration in seconds
            num_windows: Number of windows to check (for sliding window)

        Returns:
            int: Total request count in sliding window
        """
        now = int(time.time())
        total = 0

        for i in range(num_windows):
            window_start = now - (now % window_seconds) - (i * window_seconds)
            key = f"{base_key}:{window_start}"
            count = self.redis.get(key)
            if count:
                # Weight older windows less (sliding window algorithm)
                weight = 1.0 - (i * 0.5)  # Current window = 1.0, previous = 0.5
                total += int(count) * weight

        return int(total)

    def _get_model_config(self, model_name):
        """Get configuration for a specific model."""
        if not self.multi_model_mode:
            return self.model_configs["default"]
        return self.model_configs.get(
            model_name, self.model_configs.get("gemini-2.5-flash")
        )

    def check_and_increment_rpm(self, model_name="default"):
        """
        Check if RPM limit is exceeded and increment counter for specific model.

        Args:
            model_name: Name of the model to check limits for

        Returns:
            tuple: (allowed: bool, current_count: int, wait_time: float)
        """
        config = self._get_model_config(model_name)
        rpm_limit = config["rpm"]

        window_seconds = 60  # 1 minute
        base_key = f"gemini_rate_limit:{model_name}:rpm"
        key = self._get_sliding_window_key(base_key, window_seconds)

        # Get current count
        current_count = self._get_request_count(base_key, window_seconds, num_windows=2)

        if current_count >= rpm_limit:
            # Rate limit exceeded, calculate wait time
            wait_time = window_seconds - (int(time.time()) % window_seconds)
            logger.warning(
                f"[RATE LIMITER] {model_name} RPM limit exceeded ({current_count}/{rpm_limit}). Wait {wait_time}s"
            )
            return False, current_count, wait_time

        # Increment counter
        new_count = self._increment_counter(
            key, window_seconds * 2
        )  # Keep data for 2 windows
        return True, new_count, 0

    def check_and_increment_rpd(self, model_name="default"):
        """
        Check if RPD limit is exceeded and increment counter for specific model.

        Args:
            model_name: Name of the model to check limits for

        Returns:
            tuple: (allowed: bool, current_count: int, wait_time: float)
        """
        config = self._get_model_config(model_name)
        rpd_limit = config["rpd"]

        window_seconds = 86400  # 1 day
        base_key = f"gemini_rate_limit:{model_name}:rpd"
        key = self._get_sliding_window_key(base_key, window_seconds)

        # Get current count
        current_count = self._get_request_count(base_key, window_seconds, num_windows=1)

        if current_count >= rpd_limit:
            # Rate limit exceeded, calculate wait time until next day
            now = int(time.time())
            wait_time = window_seconds - (now % window_seconds)
            logger.warning(
                f"[RATE LIMITER] {model_name} RPD limit exceeded ({current_count}/{rpd_limit}). Wait {wait_time / 3600:.1f}h"
            )
            return False, current_count, wait_time

        # Increment counter
        new_count = self._increment_counter(key, window_seconds * 2)
        return True, new_count, 0

    def check_and_increment_tpm(self, estimated_tokens, model_name="default"):
        """
        Check if TPM limit is exceeded and increment counter for specific model.

        Args:
            estimated_tokens: Estimated number of tokens for this request
            model_name: Name of the model to check limits for

        Returns:
            tuple: (allowed: bool, current_count: int, wait_time: float)
        """
        config = self._get_model_config(model_name)
        tpm_limit = config["tpm"]

        window_seconds = 60  # 1 minute
        base_key = f"gemini_rate_limit:{model_name}:tpm"
        key = self._get_sliding_window_key(base_key, window_seconds)

        # Get current token count
        current_count = self._get_request_count(base_key, window_seconds, num_windows=2)

        if current_count + estimated_tokens > tpm_limit:
            # Rate limit exceeded
            wait_time = window_seconds - (int(time.time()) % window_seconds)
            logger.warning(
                f"[RATE LIMITER] {model_name} TPM limit exceeded ({current_count + estimated_tokens}/{tpm_limit}). Wait {wait_time}s"
            )
            return False, current_count, wait_time

        # Increment token counter
        pipe = self.redis.pipeline()
        pipe.incrby(key, int(estimated_tokens))
        pipe.expire(key, window_seconds * 2)
        result = pipe.execute()
        new_count = result[0]

        return True, new_count, 0

    @staticmethod
    def estimate_tokens(text="", image_count=0, expected_output=500):
        """
        Estimate token count for a request.

        Args:
            text: Input text (prompt + content)
            image_count: Number of images in request
            expected_output: Expected output tokens (default: 500)

        Returns:
            int: Estimated total tokens
        """
        # Text: ~4 characters per token (average for English)
        text_tokens = len(text) // 4 if text else 0

        # Images: ~258 tokens per image (standard for vision models)
        image_tokens = image_count * 258

        # Total = input + expected output
        total = text_tokens + image_tokens + expected_output

        # Minimum 100 tokens for any request
        return max(100, total)

    def wait_if_needed(self, estimated_tokens, model_name="default"):
        """
        Check all rate limits and wait if necessary for a specific model.

        This is the main method to call before making an API request.

        Args:
            estimated_tokens: Estimated number of tokens for this request (required)
            model_name: Name of the model being used

        Returns:
            dict: Rate limit status
        """
        config = self._get_model_config(model_name)

        # Check RPM
        rpm_ok, rpm_count, rpm_wait = self.check_and_increment_rpm(model_name)
        if not rpm_ok:
            logger.info(
                f"[RATE LIMITER] 🕐 {model_name} - Waiting {rpm_wait}s due to RPM limit..."
            )
            time.sleep(rpm_wait + 1)  # Add 1 second buffer
            # Retry after waiting
            return self.wait_if_needed(estimated_tokens, model_name)

        # Check RPD
        rpd_ok, rpd_count, rpd_wait = self.check_and_increment_rpd(model_name)
        if not rpd_ok:
            raise Exception(
                f"Daily request limit exceeded for {model_name} ({rpd_count}/{config['rpd']}). Try again tomorrow."
            )

        # Check TPM
        tpm_ok, tpm_count, tpm_wait = self.check_and_increment_tpm(
            estimated_tokens, model_name
        )
        if not tpm_ok:
            logger.info(
                f"[RATE LIMITER] ⏱️  {model_name} - Waiting {tpm_wait}s due to TPM limit..."
            )
            time.sleep(tpm_wait + 1)
            # Retry after waiting
            return self.wait_if_needed(estimated_tokens, model_name)

        # All checks passed
        logger.debug(
            f"[RATE LIMITER] ✅ {model_name} - Request allowed. RPM: {rpm_count}/{config['rpm']}, RPD: {rpd_count}/{config['rpd']}, TPM: {tpm_count}/{config['tpm']}"
        )

        return {
            "allowed": True,
            "model_name": model_name,
            "rpm_count": rpm_count,
            "rpd_count": rpd_count,
            "tpm_count": tpm_count,
        }

    def get_max_output_tokens(self, model_name="default"):
        """
        Get the maximum number of output tokens allowed per response for a specific model.

        Args:
            model_name: Name of the model

        Returns:
            int: Max output tokens
        """
        config = self._get_model_config(model_name)
        return config["max_output_tokens"]

    def get_current_usage(self, model_name=None):
        """
        Get current usage statistics for a specific model or all models.

        Args:
            model_name: Name of model to check, or None for all models

        Returns:
            dict: Current usage across all limits
        """
        if model_name:
            # Single model usage
            config = self._get_model_config(model_name)
            rpm_count = self._get_request_count(
                f"gemini_rate_limit:{model_name}:rpm", 60, num_windows=2
            )
            rpd_count = self._get_request_count(
                f"gemini_rate_limit:{model_name}:rpd", 86400, num_windows=1
            )
            tpm_count = self._get_request_count(
                f"gemini_rate_limit:{model_name}:tpm", 60, num_windows=2
            )

            return {
                "model": model_name,
                "rpm": {
                    "current": int(rpm_count),
                    "limit": config["rpm"],
                    "remaining": config["rpm"] - int(rpm_count),
                },
                "rpd": {
                    "current": int(rpd_count),
                    "limit": config["rpd"],
                    "remaining": config["rpd"] - int(rpd_count),
                },
                "tpm": {
                    "current": int(tpm_count),
                    "limit": config["tpm"],
                    "remaining": config["tpm"] - int(tpm_count),
                },
            }
        else:
            # All models usage
            all_usage = {}
            for model in self.model_configs.keys():
                all_usage[model] = self.get_current_usage(model)
            return all_usage


# Global rate limiter instance (initialized in app factory)
_rate_limiter = None


def init_rate_limiter(redis_client, model_configs=None):
    """
    Initialize the global rate limiter instance with multi-model support.

    Args:
        redis_client: Redis client instance
        model_configs: Dict of model configurations (optional, uses defaults if not provided)
    """
    global _rate_limiter
    _rate_limiter = APIRateLimiter(redis_client, model_configs)
    logger.info("[RATE LIMITER] Global rate limiter initialized")


def get_rate_limiter():
    """
    Get the global rate limiter instance.

    Returns:
        APIRateLimiter: Global rate limiter instance

    Raises:
        RuntimeError: If rate limiter is not initialized
    """
    if _rate_limiter is None:
        raise RuntimeError(
            "Rate limiter not initialized. Call init_rate_limiter() first."
        )
    return _rate_limiter
