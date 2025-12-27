import logging

logger = logging.getLogger(__name__)

try:
    from app.prompts import get_prompt, get_system_instruction  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    logger.error("[GEMINI] Failed to import prompt management - prompts will not work")
    get_prompt = None  # type: ignore
    get_system_instruction = None  # type: ignore

try:
    from app.services.api_rate_limiter import (  # type: ignore
        APIRateLimiter,
        get_rate_limiter,
    )

    RATE_LIMITER_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    logger.warning(
        "[GEMINI] Rate limiter not available - API calls will not be rate limited"
    )
    RATE_LIMITER_AVAILABLE = False
    APIRateLimiter = None  # type: ignore
    get_rate_limiter = None  # type: ignore

try:
    from app.ai_config.gemini_models import (  # type: ignore
        TASK_MODEL_MAPPING,
        get_model_for_task,
    )

    HYBRID_MODELS_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    logger.warning(
        "[GEMINI] Hybrid model configuration not available - using single model"
    )
    HYBRID_MODELS_AVAILABLE = False
    get_model_for_task = None  # type: ignore
    TASK_MODEL_MAPPING = {}  # type: ignore

__all__ = [
    "APIRateLimiter",
    "HYBRID_MODELS_AVAILABLE",
    "RATE_LIMITER_AVAILABLE",
    "TASK_MODEL_MAPPING",
    "get_model_for_task",
    "get_prompt",
    "get_rate_limiter",
    "get_system_instruction",
]
