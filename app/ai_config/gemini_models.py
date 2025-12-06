"""
Gemini Models Configuration - Hybrid Model Strategy

This file defines all available Gemini models, their rate limits, and task-to-model mappings.
Easy to update when switching models or adjusting limits.

Available Models (Free Tier):
- Gemini 2.5 Pro: High-quality, low RPM (2), best for critical verification
- Gemini 2.5 Flash: Balanced quality/speed (10 RPM), for standard fact-checking
- Gemini 2.5 Flash-Lite: Faster, higher limits (15 RPM), for quick tasks
- Gemini 2.0 Flash: Fast, high TPM (1M), for bulk operations
- Gemini 2.0 Flash-Lite: Fastest, highest RPM (30), for lightweight tasks
"""

import logging
import os

logger = logging.getLogger(__name__)

# ===========================
# DEFAULT MAX OUTPUT TOKENS (from environment)
# ===========================
# Single source of truth - loaded from .env via config.py
# This value is used as the default for all models unless overridden per-model
DEFAULT_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "8192"))

# ===========================
# MODEL NAME CONSTANTS
# ===========================

MODEL_PRO_2_5 = "gemini-2.5-pro"
MODEL_FLASH_2_5 = "gemini-2.5-flash"
MODEL_FLASH_2_5_PREVIEW = "gemini-2.5-flash-preview"
MODEL_FLASH_LITE_2_5 = "gemini-2.5-flash-lite"
MODEL_FLASH_LITE_2_5_PREVIEW = "gemini-2.5-flash-lite-preview"
MODEL_FLASH_2_0 = "gemini-2.0-flash"
MODEL_FLASH_LITE_2_0 = "gemini-2.0-flash-lite"

# ===========================
# MODEL DEFINITIONS
# ===========================

GEMINI_MODELS = {
    # High-quality model for critical verification tasks
    MODEL_PRO_2_5: {
        "rpm": 2,  # Requests Per Minute
        "rpd": 50,  # Requests Per Day
        "tpm": 125000,  # Tokens Per Minute
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "critical",
        "description": "Highest quality model for critical fact-checking and complex verification",
    },
    # Balanced model for standard fact-checking
    MODEL_FLASH_2_5: {
        "rpm": 10,
        "rpd": 250,
        "tpm": 250000,
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "high",
        "description": "Balanced quality and speed for standard fact-checking",
    },
    # Preview version with same limits
    MODEL_FLASH_2_5_PREVIEW: {
        "rpm": 10,
        "rpd": 250,
        "tpm": 250000,
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "high",
        "description": "Preview version of Flash with latest features",
    },
    # Faster model for quick classification tasks
    MODEL_FLASH_LITE_2_5: {
        "rpm": 15,
        "rpd": 1000,
        "tpm": 250000,
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "medium",
        "description": "Lighter model for quick classification and simple tasks",
    },
    # Preview version
    MODEL_FLASH_LITE_2_5_PREVIEW: {
        "rpm": 15,
        "rpd": 1000,
        "tpm": 250000,
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "medium",
        "description": "Preview version of Flash-Lite",
    },
    # Fast model with high token limit for text extraction
    MODEL_FLASH_2_0: {
        "rpm": 15,
        "rpd": 200,
        "tpm": 1000000,  # 1M tokens/minute!
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "medium",
        "description": "Fast model with high token throughput for bulk operations",
    },
    # Fastest model for lightweight tasks
    MODEL_FLASH_LITE_2_0: {
        "rpm": 30,
        "rpd": 200,
        "tpm": 1000000,
        "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
        "priority": "low",
        "description": "Fastest model for lightweight text extraction and simple queries",
    },
}

# ===========================
# TASK-TO-MODEL MAPPING
# ===========================

TASK_MODEL_MAPPING = {
    # Critical tasks - Use best model (2.5 Pro or 2.5 Flash)
    "holistic_verification": {
        "primary": MODEL_FLASH_2_5,  # Use Flash as primary (good balance)
        "fallback": MODEL_PRO_2_5,  # Fallback to Pro if Flash is rate limited
        "description": "Full fact-checking with web search",
        "importance": "critical",
    },
    "relevance_check": {
        "primary": MODEL_FLASH_2_5,  # Important security check
        "fallback": MODEL_FLASH_LITE_2_5,
        "description": "Content-caption relevance verification",
        "importance": "high",
    },
    # Medium priority - Use Flash-Lite or 2.0 Flash
    "classification": {
        "primary": MODEL_FLASH_LITE_2_5,  # Fast classification
        "fallback": MODEL_FLASH_2_0,
        "description": "Content nature classification (personal/factual)",
        "importance": "medium",
    },
    "text_extraction": {
        "primary": MODEL_FLASH_LITE_2_0,  # Fastest for OCR
        "fallback": MODEL_FLASH_2_0,
        "description": "Text extraction from images (OCR)",
        "importance": "medium",
    },
    "speech_extraction": {
        "primary": MODEL_FLASH_2_0,  # Higher quality for audio
        "fallback": MODEL_FLASH_LITE_2_0,
        "description": "Speech transcription from videos",
        "importance": "medium",
    },
    # Low priority - Use fastest models
    "search": {
        "primary": MODEL_FLASH_LITE_2_0,  # Semantic search
        "fallback": MODEL_FLASH_LITE_2_5,
        "description": "Semantic content search",
        "importance": "low",
    },
    "comment_suggestion": {
        "primary": MODEL_FLASH_LITE_2_0,  # Quick suggestions
        "fallback": MODEL_FLASH_LITE_2_5,
        "description": "AI comment suggestions",
        "importance": "low",
    },
    "content_moderation": {
        "primary": MODEL_FLASH_LITE_2_5,  # Moderation needs some quality
        "fallback": MODEL_FLASH_2_0,
        "description": "Content moderation and safety checks",
        "importance": "medium",
    },
    # Reel AI Chat - conversational, needs good quality
    "reel_chat": {
        "primary": MODEL_FLASH_2_0,  # Good balance for chat
        "fallback": MODEL_FLASH_LITE_2_5,
        "description": "AI chat about reel content and fact-checks",
        "importance": "medium",
    },
}

# ===========================
# MODEL SELECTION STRATEGY
# ===========================


def get_model_for_task(task_type, prefer_quality=False):
    """
    Get the appropriate model for a given task.

    Args:
        task_type: Type of task (e.g., 'holistic_verification', 'text_extraction')
        prefer_quality: If True, prefer higher quality models even if slower

    Returns:
        tuple: (model_name, model_config, task_info)
    """
    # Get task configuration
    if task_type not in TASK_MODEL_MAPPING:
        logger.warning(
            f"[MODEL SELECT] Unknown task type '{task_type}', using default model"
        )
        task_type = "classification"  # Default to medium priority

    task_info = TASK_MODEL_MAPPING[task_type]

    # Select model based on preference
    if prefer_quality:
        # Prefer fallback (usually higher quality) when quality is important
        model_name = task_info.get("fallback", task_info["primary"])
    else:
        # Use primary (default/faster) model for normal operations
        model_name = task_info["primary"]

    # Get model configuration
    model_config = GEMINI_MODELS.get(model_name)

    if not model_config:
        logger.error(f"[MODEL SELECT] Model '{model_name}' not found in configuration!")
        # Fallback to a safe default
        model_name = MODEL_FLASH_2_5
        model_config = GEMINI_MODELS[model_name]

    logger.info(
        f"[MODEL SELECT] Task: '{task_type}' -> Model: '{model_name}' ({task_info['importance']} priority)"
    )

    return model_name, model_config, task_info


def get_all_models():
    """Get all available models."""
    return GEMINI_MODELS


def get_model_config(model_name):
    """Get configuration for a specific model."""
    return GEMINI_MODELS.get(model_name)


# ===========================
# ENVIRONMENT VARIABLE OVERRIDES
# ===========================


def apply_env_overrides():
    """
    Apply environment variable overrides to model configurations.
    Allows easy customization without changing code.

    Environment variables:
    - GEMINI_DEFAULT_MODEL: Override default model
    - GEMINI_<TASK>_MODEL: Override model for specific task (e.g., GEMINI_VERIFICATION_MODEL)
    - GEMINI_<MODEL>_RPM: Override RPM for specific model
    - GEMINI_<MODEL>_RPD: Override RPD for specific model
    - GEMINI_<MODEL>_TPM: Override TPM for specific model
    """
    # Override default model for critical tasks
    default_model = os.getenv("GEMINI_DEFAULT_MODEL")
    if default_model and default_model in GEMINI_MODELS:
        logger.info(f"[CONFIG] Using custom default model: {default_model}")
        # Update all critical tasks to use this model
        for _task, config in TASK_MODEL_MAPPING.items():
            if config["importance"] == "critical":
                config["primary"] = default_model

    # Override specific task models
    task_overrides = {
        "GEMINI_VERIFICATION_MODEL": "holistic_verification",
        "GEMINI_EXTRACTION_MODEL": "text_extraction",
        "GEMINI_CLASSIFICATION_MODEL": "classification",
    }

    for env_var, task_type in task_overrides.items():
        model_name = os.getenv(env_var)
        if model_name and model_name in GEMINI_MODELS:
            logger.info(f"[CONFIG] Override: {task_type} -> {model_name}")
            TASK_MODEL_MAPPING[task_type]["primary"] = model_name

    # Override model limits
    for model_name in GEMINI_MODELS.keys():
        model_key = model_name.upper().replace("-", "_").replace(".", "_")

        rpm_override = os.getenv(f"{model_key}_RPM")
        if rpm_override:
            GEMINI_MODELS[model_name]["rpm"] = int(rpm_override)
            logger.info(f"[CONFIG] Override: {model_name} RPM -> {rpm_override}")

        rpd_override = os.getenv(f"{model_key}_RPD")
        if rpd_override:
            GEMINI_MODELS[model_name]["rpd"] = int(rpd_override)
            logger.info(f"[CONFIG] Override: {model_name} RPD -> {rpd_override}")

        tpm_override = os.getenv(f"{model_key}_TPM")
        if tpm_override:
            GEMINI_MODELS[model_name]["tpm"] = int(tpm_override)
            logger.info(f"[CONFIG] Override: {model_name} TPM -> {tpm_override}")


# Apply overrides on module import
apply_env_overrides()


# ===========================
# USAGE ANALYTICS
# ===========================


def get_estimated_usage_for_25_users():
    """
    Estimate API usage for 25 beta users to ensure we stay within limits.

    Assumptions (per user per day):
    - 10 posts/reels created
    - Each requires: text extraction (1 call) + verification (1 call)
    - 5 searches
    - 10 comment suggestions

    Returns:
        dict: Estimated usage and whether we're within limits
    """
    users = 25

    # Daily usage per user
    daily_per_user = {
        "text_extraction": 10,  # 10 posts/reels
        "holistic_verification": 10,  # 10 fact checks
        "search": 5,  # 5 searches
        "comment_suggestion": 10,  # 10 AI comments
        "relevance_check": 2,  # 2 relevance checks
    }

    # Total daily requests by task type
    total_daily = {task: count * users for task, count in daily_per_user.items()}

    # Map to models and sum up
    model_usage = {}
    for task_type, count in total_daily.items():
        model_name, model_config, _ = get_model_for_task(task_type)
        if model_name not in model_usage:
            model_usage[model_name] = {"requests": 0, "limit": model_config["rpd"]}
        model_usage[model_name]["requests"] += count

    # Check if within limits
    within_limits = all(
        usage["requests"] <= usage["limit"] for usage in model_usage.values()
    )

    return {
        "users": users,
        "total_daily_requests": sum(total_daily.values()),
        "by_model": model_usage,
        "within_limits": within_limits,
        "utilization": {
            model: f"{(usage['requests'] / usage['limit'] * 100):.1f}%"
            for model, usage in model_usage.items()
        },
    }


# Log usage estimate on startup
if __name__ != "__main__":
    usage = get_estimated_usage_for_25_users()
    logger.info("=" * 80)
    logger.info("[GEMINI CONFIG] Estimated usage for 25 beta users:")
    logger.info(f"  Total daily requests: {usage['total_daily_requests']}")
    for model, data in usage["by_model"].items():
        logger.info(
            f"  {model}: {data['requests']}/{data['limit']} requests ({usage['utilization'][model]} utilization)"
        )
    if usage["within_limits"]:
        logger.info("  ✅ WITHIN LIMITS - Configuration looks good!")
    else:
        logger.warning("  ⚠️  OVER LIMITS - Consider adjusting model distribution!")
    logger.info("=" * 80)
