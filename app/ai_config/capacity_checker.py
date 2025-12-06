"""
Model Capacity Checker for Smart Model Selection

Checks real-time availability and quota usage of Gemini models
by reading rate limit counters from Redis.
"""

import logging
import time

logger = logging.getLogger(__name__)


class ModelCapacityChecker:
    """
    Checks real-time capacity and availability of Gemini models.

    Uses Redis rate limit counters to determine which models have
    available quota (RPM, RPD, TPM) for intelligent load balancing.
    """

    def __init__(self, rate_limiter, model_configs):
        """
        Initialize capacity checker.

        Args:
            rate_limiter: APIRateLimiter instance (has Redis client)
            model_configs: Dict of model configurations from gemini_models.py
        """
        self.rate_limiter = rate_limiter
        self.model_configs = model_configs

        if not hasattr(rate_limiter, "redis"):
            raise ValueError("Rate limiter must have a 'redis' attribute")

        logger.info("[CAPACITY CHECKER] Initialized with Redis-based quota tracking")

    def get_model_capacity(self, model_name: str) -> dict:
        """
        Get current capacity info for a specific model.

        Args:
            model_name: Name of the model (e.g., 'gemini-2.5-flash')

        Returns:
            dict: Capacity information including usage and availability
        """
        if model_name not in self.model_configs:
            logger.warning(
                f"[CAPACITY] Unknown model '{model_name}', assuming unavailable"
            )
            return {
                "available": False,
                "reason": "unknown_model",
                "rpm_remaining": 0,
                "rpd_remaining": 0,
                "load_percentage": 100,
            }

        model_config = self.model_configs[model_name]
        rpm_limit = model_config["rpm"]
        rpd_limit = model_config["rpd"]

        # Get current usage from Redis
        rpm_used = self._get_request_count(model_name, "rpm", window_seconds=60)
        rpd_used = self._get_request_count(model_name, "rpd", window_seconds=86400)

        rpm_remaining = max(0, rpm_limit - rpm_used)
        rpd_remaining = max(0, rpd_limit - rpd_used)

        # Calculate load percentage (based on RPM since it's the tighter limit)
        load_percentage = int((rpm_used / rpm_limit) * 100) if rpm_limit > 0 else 100

        # Determine availability
        available = rpm_remaining > 0 and rpd_remaining > 0

        capacity_info = {
            "available": available,
            "rpm_used": rpm_used,
            "rpm_limit": rpm_limit,
            "rpm_remaining": rpm_remaining,
            "rpd_used": rpd_used,
            "rpd_limit": rpd_limit,
            "rpd_remaining": rpd_remaining,
            "load_percentage": load_percentage,
            "reason": "available" if available else "rate_limited",
        }

        logger.debug(
            f"[CAPACITY] {model_name}: "
            f"{rpm_used}/{rpm_limit} RPM, "
            f"{rpd_used}/{rpd_limit} RPD, "
            f"{load_percentage}% load"
        )

        return capacity_info

    def get_available_models_for_task(self, task_type: str) -> dict:
        """
        Get capacity info for all models suitable for a task.

        Args:
            task_type: Type of task (e.g., 'holistic_verification')

        Returns:
            dict: Capacity info for each candidate model
        """
        from app.ai_config.gemini_models import TASK_MODEL_MAPPING

        task_info = TASK_MODEL_MAPPING.get(task_type, {})
        primary = task_info.get("primary")
        fallback = task_info.get("fallback")

        candidate_models = [m for m in [primary, fallback] if m]

        if not candidate_models:
            logger.warning(f"[CAPACITY] No models configured for task '{task_type}'")
            return {}

        capacity_map = {}
        for model_name in candidate_models:
            capacity_map[model_name] = self.get_model_capacity(model_name)

        # Log summary
        available_count = sum(1 for c in capacity_map.values() if c["available"])
        logger.info(
            f"[CAPACITY] Task '{task_type}': {available_count}/{len(capacity_map)} models available"
        )

        return capacity_map

    def get_best_available_model(self, candidate_models: list) -> str | None:
        """
        Get the best available model from a list of candidates.

        Args:
            candidate_models: List of model names in order of preference

        Returns:
            str | None: Best available model name, or None if all rate-limited
        """
        for model_name in candidate_models:
            capacity = self.get_model_capacity(model_name)
            if capacity["available"]:
                logger.info(
                    f"[CAPACITY] Best available: {model_name} "
                    f"({capacity['rpm_remaining']}/{capacity['rpm_limit']} RPM left)"
                )
                return model_name

        logger.warning(f"[CAPACITY] All models rate-limited: {candidate_models}")
        return None

    def get_all_models_status(self) -> dict:
        """
        Get capacity status for ALL configured models.

        Returns:
            dict: Capacity info for every model in the system
        """
        status = {}
        for model_name in self.model_configs.keys():
            status[model_name] = self.get_model_capacity(model_name)

        # Summary stats
        total_models = len(status)
        available_models = sum(1 for s in status.values() if s["available"])
        avg_load = (
            sum(s["load_percentage"] for s in status.values()) / total_models
            if total_models > 0
            else 0
        )

        logger.info(
            f"[CAPACITY] System status: {available_models}/{total_models} models available, "
            f"avg load: {avg_load:.1f}%"
        )

        return status

    def _get_request_count(
        self, model_name: str, limit_type: str, window_seconds: int
    ) -> int:
        """
        Get request count from Redis for a specific model and limit type.

        Args:
            model_name: Model name
            limit_type: 'rpm', 'rpd', or 'tpm'
            window_seconds: Window duration

        Returns:
            int: Current request count
        """
        try:
            base_key = f"gemini_rate_limit:{model_name}:{limit_type}"

            # Use same sliding window logic as rate limiter
            now = int(time.time())
            total = 0

            # Check current and previous window for sliding window
            num_windows = 2 if limit_type == "rpm" else 1

            for i in range(num_windows):
                window_start = now - (now % window_seconds) - (i * window_seconds)
                key = f"{base_key}:{window_start}"

                count = self.rate_limiter.redis.get(key)
                if count:
                    # Weight older windows less (same as rate limiter)
                    weight = 1.0 - (i * 0.5) if limit_type == "rpm" else 1.0
                    total += int(count) * weight

            return int(total)

        except Exception as e:
            logger.error(f"[CAPACITY] Error reading {limit_type} for {model_name}: {e}")
            # On error, assume model is at capacity (conservative)
            return self.model_configs.get(model_name, {}).get(limit_type, 999999)
