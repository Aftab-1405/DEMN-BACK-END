import json
import logging
import mimetypes
import os
import random
import re
import time
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from google import genai
from google.genai.errors import ClientError
from moviepy.editor import VideoFileClip
from PIL import Image

from .dependencies import (
    HYBRID_MODELS_AVAILABLE,
    RATE_LIMITER_AVAILABLE,
    TASK_MODEL_MAPPING,
    get_model_for_task,
    get_prompt,
    get_rate_limiter,
    get_system_instruction,
)

logger = logging.getLogger(__name__)

MAX_VIDEO_SIZE_MB = 20
MAX_IMAGE_SIZE_MB = 5


class GeminiBaseService:
    """Shared plumbing for Gemini integrations (client, rate limit, failover)."""

    def __init__(self, api_key: str) -> None:
        if not api_key:
            raise ValueError("Gemini API key is required")

        logger.info("[GEMINI V3] Initializing Gemini service")
        self.client = genai.Client(api_key=api_key)
        self.hybrid_models_enabled = HYBRID_MODELS_AVAILABLE

        if self.hybrid_models_enabled:
            logger.info(
                "[GEMINI V3] 🎯 HYBRID MODEL MODE ENABLED - Using task-optimized models"
            )
            logger.info(
                f"[GEMINI V3] Available tasks: {', '.join(TASK_MODEL_MAPPING.keys())}"
            )
        else:
            self.default_model_id = os.getenv(
                "GEMINI_MODEL_ID", "gemini-2.5-flash-lite"
            )
            logger.info(f"[GEMINI V3] Using single model: {self.default_model_id}")

        self.rate_limiter = None
        if RATE_LIMITER_AVAILABLE and get_rate_limiter:
            try:
                self.rate_limiter = get_rate_limiter()
                logger.info("[GEMINI V3] ✅ Rate limiter enabled (multi-model support)")
            except RuntimeError:
                logger.warning(
                    "[GEMINI V3] ⚠️ Rate limiter not initialized - API calls will not be rate limited"
                )

        # Initialize smart model selector
        self.smart_selector = None
        smart_selection_enabled = (
            os.getenv("SMART_MODEL_SELECTION_ENABLED", "false").lower() == "true"
        )

        if smart_selection_enabled and self.hybrid_models_enabled and self.rate_limiter:
            try:
                from app.ai_config.capacity_checker import ModelCapacityChecker
                from app.ai_config.content_analyzer import ContentComplexityAnalyzer
                from app.ai_config.gemini_models import GEMINI_MODELS
                from app.ai_config.smart_selector import SmartModelSelector

                analyzer = ContentComplexityAnalyzer()
                capacity_checker = ModelCapacityChecker(
                    self.rate_limiter, GEMINI_MODELS
                )
                self.smart_selector = SmartModelSelector(analyzer, capacity_checker)

                logger.info(
                    "[GEMINI V3] 🧠 SMART MODEL SELECTION ENABLED - Intelligent routing active"
                )
            except Exception as e:
                logger.warning(
                    f"[GEMINI V3] ⚠️ Failed to initialize smart selector: {e}. Falling back to static selection"
                )
                self.smart_selector = None
        else:
            if not smart_selection_enabled:
                logger.info(
                    "[GEMINI V3] Smart selection disabled (set SMART_MODEL_SELECTION_ENABLED=true to enable)"
                )

        logger.info("[GEMINI V3] 🚀 Client initialized successfully")

    # ------------------------------------------------------------------
    # Prompt utilities
    # ------------------------------------------------------------------
    def _resolve_prompt(
        self,
        prompt_name: str,
        fallback_builder: Callable[[], str] | None = None,
        **kwargs: Any,
    ) -> str:
        """Fetch prompt via centralized manager with graceful fallback.

        Args:
            prompt_name: Key to look up in centralized prompts package
            fallback_builder: Optional fallback callable. If None, raises RuntimeError
                              if prompt is not found.
            **kwargs: Variables to format into the prompt template

        Returns:
            Formatted prompt string

        Raises:
            RuntimeError: If prompt not found and no fallback provided
        """
        if get_prompt:
            try:
                return get_prompt(prompt_name, **kwargs)
            except (KeyError, ValueError) as exc:  # pragma: no cover - defensive log
                logger.error(f"[GEMINI] Failed to load {prompt_name} prompt: {exc}")
                if fallback_builder is None:
                    raise RuntimeError(
                        f"{prompt_name} prompt not found in prompts package"
                    ) from exc
        elif fallback_builder is None:
            raise RuntimeError(
                f"Prompts package not available and no fallback for {prompt_name}"
            )
        return fallback_builder()

    def _resolve_system_instruction(
        self,
        prompt_name: str,
        fallback_builder: Callable[[], str] | None = None,
    ) -> str:
        """Fetch system instruction for a prompt.

        Args:
            prompt_name: Key to look up in centralized prompts package
            fallback_builder: Optional fallback callable. If None, raises RuntimeError
                              if prompt is not found.

        Returns:
            System instruction string for GenerateContentConfig

        Raises:
            RuntimeError: If prompt not found and no fallback provided
        """
        if get_system_instruction:
            try:
                return get_system_instruction(prompt_name)
            except (KeyError, ValueError) as exc:  # pragma: no cover - defensive log
                logger.error(f"[GEMINI] Failed to load {prompt_name} system instruction: {exc}")
                if fallback_builder is None:
                    raise RuntimeError(
                        f"{prompt_name} system instruction not found in prompts package"
                    ) from exc
        elif fallback_builder is None:
            raise RuntimeError(
                f"Prompts package not available and no fallback for {prompt_name}"
            )
        return fallback_builder()

    # ------------------------------------------------------------------
    # Model handling & failover
    # ------------------------------------------------------------------
    def _select_model_for_task(
        self,
        task_type: str,
        caption: str = "",
        extracted_text: str = "",
        image_present: bool = False,
        video_present: bool = False,
        prefer_quality: bool = False,
    ) -> str:
        """
        Select best model for task using smart selection if enabled.

        Args:
            task_type: Type of task
            caption: Content caption (for smart selection)
            extracted_text: Extracted text (for smart selection)
            image_present: Whether content has images
            video_present: Whether content is video
            prefer_quality: Force high quality model

        Returns:
            str: Selected model name
        """
        # Try smart selection first (if enabled)
        if self.smart_selector:
            try:
                model_name, reason = self.smart_selector.select_best_model(
                    task_type=task_type,
                    caption=caption,
                    extracted_text=extracted_text,
                    image_present=image_present,
                    video_present=video_present,
                    prefer_quality=prefer_quality,
                )
                logger.info(
                    f"[SMART SELECT] 🧠 Task: '{task_type}' → '{model_name}' ({reason})"
                )
                return model_name
            except Exception as e:
                logger.warning(
                    f"[SMART SELECT] Failed ({e}), falling back to static selection"
                )
                # Fall through to static selection

        # Fall back to static selection
        candidates, task_info = self._get_model_candidates(task_type)
        model_name = candidates[0]

        if task_info:
            logger.info(
                f"[MODEL SELECT] 🎯 Task: '{task_type}' ({task_info.get('importance', 'default')}) -> Model: '{model_name}'"
            )
            logger.debug(
                f"[MODEL SELECT] Description: {task_info.get('description', 'N/A')}"
            )
        else:
            logger.info(
                f"[MODEL SELECT] 🎯 Task: '{task_type}' -> Model: '{model_name}' (hybrid disabled)"
            )
        return model_name

    def _get_model_candidates(
        self, task_type: str
    ) -> tuple[list[str], dict[str, Any] | None]:
        if not self.hybrid_models_enabled or not get_model_for_task:
            default_model = getattr(self, "default_model_id", "gemini-2.5-flash")
            task_info = {
                "primary": default_model,
                "fallback": None,
                "importance": "default",
                "description": "Hybrid mode disabled",
            }
            return [default_model], task_info

        model_name, _, task_info = get_model_for_task(task_type)
        candidates = [model_name]

        alternate = self._get_alternate_model(task_info, model_name)
        if alternate and alternate not in candidates:
            candidates.append(alternate)

        return candidates, task_info

    @staticmethod
    def _get_alternate_model(
        task_info: dict[str, Any] | None, current_model: str
    ) -> str | None:
        if not task_info:
            return None

        primary = task_info.get("primary")
        fallback = task_info.get("fallback")

        for candidate in (primary, fallback):
            if candidate and candidate != current_model:
                return candidate
        return None

    @staticmethod
    def _should_failover_on_error(error: Exception) -> bool:
        if isinstance(error, ClientError):
            error_text = str(error).lower()
            model_keywords = [
                "model overloaded",
                "model unavailable",
                "model not available",
            ]
            if any(keyword in error_text for keyword in model_keywords):
                return True
            if "unavailable" in error_text and "model" in error_text:
                return True
            if "resource exhausted" in error_text or "server overloaded" in error_text:
                return True
        return False

    def _execute_with_model_failover(
        self, task_type: str, executor: Callable[[str], Any]
    ) -> Any:
        candidates, _ = self._get_model_candidates(task_type)
        last_error: Exception | None = None

        for idx, model_name in enumerate(candidates):
            try:
                return executor(model_name)
            except Exception as error:  # pragma: no cover - network edge cases
                should_failover = self._should_failover_on_error(error)
                has_alternate = idx < len(candidates) - 1

                if should_failover and has_alternate:
                    next_model = candidates[idx + 1]
                    logger.warning(
                        f"[MODEL FAILOVER] '{model_name}' unavailable for task '{task_type}' ({error}). Switching to '{next_model}'."
                    )
                    last_error = error
                    continue
                raise

        if last_error:
            raise last_error
        raise RuntimeError("Model failover exhausted without returning a result")

    # ------------------------------------------------------------------
    # Rate limiting helpers
    # ------------------------------------------------------------------
    def _apply_rate_limit(
        self, estimated_tokens: int = 1000, model_name: str = "default"
    ) -> dict[str, Any]:
        if self.rate_limiter:
            return self.rate_limiter.wait_if_needed(estimated_tokens, model_name)
        return {"allowed": True}

    def _get_max_output_tokens(self, model_name: str = "default") -> int:
        if self.rate_limiter:
            return self.rate_limiter.get_max_output_tokens(model_name)
        return 4096

    def _retry_with_backoff(
        self,
        func: Callable[..., Any],
        *args: Any,
        max_retries: int = 5,
        estimated_tokens: int,
        model_name: str = "default",
        **kwargs: Any,
    ) -> Any:
        self._apply_rate_limit(estimated_tokens, model_name)

        for attempt in range(max_retries):
            try:
                return func(*args, **kwargs)
            except Exception as exc:  # pragma: no cover - runtime defensive branch
                error_str = str(exc)
                error_class = exc.__class__.__name__
                is_rate_limit = "429" in error_str or "RESOURCE_EXHAUSTED" in error_str
                is_server_error = (
                    "503" in error_str
                    or "500" in error_str
                    or "UNAVAILABLE" in error_str
                    or "overloaded" in error_str.lower()
                )
                is_retryable = is_rate_limit or is_server_error

                if is_retryable and attempt < max_retries - 1:
                    delay_match = re.search(r"retry in (\d+\.?\d*)s", error_str)
                    if delay_match:
                        wait_time = float(delay_match.group(1))
                    else:
                        if is_server_error:
                            wait_time = min(5 * (2**attempt), 120)
                        else:
                            wait_time = min(2**attempt, 60)
                        wait_time += random.uniform(0, wait_time * 0.1)  # noqa: S311 - jitter backoff

                    error_type = "Server overload" if is_server_error else "Rate limit"
                    logger.warning(
                        f"[GEMINI RETRY] {error_type} ({error_class}). Waiting {wait_time:.1f}s before retry {attempt + 1}/{max_retries}"
                    )
                    time.sleep(wait_time)
                elif is_retryable:
                    logger.error(
                        f"[GEMINI ERROR] Max retries ({max_retries}) exceeded. Final error: {error_class}: {error_str[:200]}"
                    )
                    raise
                else:
                    logger.error(
                        f"[GEMINI ERROR] Non-retryable error: {error_class}: {error_str[:200]}"
                    )
                    raise
        raise RuntimeError("Retry logic failed unexpectedly")

    # ------------------------------------------------------------------
    # Parsing helpers
    # ------------------------------------------------------------------
    def _extract_json(self, text: str) -> dict[str, Any] | None:
        if len(text) > 50000:
            logger.warning(
                f"[GEMINI WARNING] Response too large ({len(text)} chars), truncating"
            )
            text = text[:50000]

        text = re.sub(r"```json\s*", "", text)
        text = re.sub(r"```\s*$", "", text)
        text = text.strip()

        start_idx = text.find("{")
        end_idx = text.rfind("}")

        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            json_str = text[start_idx : end_idx + 1]
            
            # Fix common Gemini quirk: double curly braces {{ and }}
            # This happens when the model outputs template-style braces
            if json_str.startswith("{{") and json_str.endswith("}}"):
                json_str = json_str[1:-1]  # Remove outer braces
                logger.debug("[GEMINI] Fixed double curly braces in JSON response")
            
            # Also handle cases where {{ appears at the start only
            elif json_str.startswith("{{"):
                json_str = json_str[1:]
                logger.debug("[GEMINI] Fixed leading double curly brace in JSON response")
            
            # Or }} at the end only
            elif json_str.endswith("}}") and not json_str.endswith("}}}"):
                # Count braces to ensure we're not breaking valid nested JSON
                open_count = json_str.count("{")
                close_count = json_str.count("}")
                if close_count > open_count:
                    json_str = json_str[:-1]
                    logger.debug("[GEMINI] Fixed trailing double curly brace in JSON response")
            
            try:
                return json.loads(json_str)
            except json.JSONDecodeError as exc:
                logger.error(f"[GEMINI ERROR] JSON decode error: {exc}")
                logger.error(f"[GEMINI ERROR] Failed to parse: {json_str[:300]}")
                return None

        logger.warning("[GEMINI WARNING] No JSON found in response")
        return None

    # ------------------------------------------------------------------
    # Relevance heuristics
    # ------------------------------------------------------------------
    def _has_factual_keywords(self, text: str) -> bool:
        factual_keywords = [
            "breaking",
            "confirmed",
            "announced",
            "reveals",
            "discovers",
            "scientists",
            "doctors",
            "government",
            "study shows",
            "research proves",
            "experts say",
            "report confirms",
            "leaked",
            "exposed",
            "truth about",
            "media hiding",
            "before they delete",
            "share before removed",
            "official",
            "ministry",
            "parliament",
            "court",
            "supreme court",
        ]
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in factual_keywords)

    def _is_social_only_caption(self, caption: str | None) -> bool:
        if not caption:
            return True
        if len(caption) > 1000:
            return False
        cleaned = re.sub(
            r"[#@\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF!?,.\s]+",
            "",
            caption,
        )
        return len(cleaned) < 10

    def _text_similarity(self, text1: str | None, text2: str | None) -> float:
        if not text1 or not text2:
            return 0.0
        return SequenceMatcher(None, text1.lower(), text2.lower()).ratio()

    def _should_check_relevance(
        self, caption: str | None, extracted_text: str | None
    ) -> bool:
        if not caption:
            return False
        if self._is_social_only_caption(caption):
            logger.debug(
                "[RELEVANCE] Skipping check - social-only caption (emojis/hashtags)"
            )
            return False
        if extracted_text and len(extracted_text) > 20:
            similarity = self._text_similarity(extracted_text, caption)
            if similarity > 0.7:
                logger.debug(
                    f"[RELEVANCE] Skipping check - caption matches extracted text ({similarity:.2f})"
                )
                return False

        media_has_text = extracted_text and len(extracted_text) > 20
        if not media_has_text:
            logger.info("[RELEVANCE] ⚠️ Media has no text but caption exists")
            logger.info(f"[RELEVANCE] Caption: '{caption[:80]}...'")
            logger.info(
                "[RELEVANCE] CHECK REQUIRED: Let AI determine if caption matches media"
            )
            return True

        has_factual = self._has_factual_keywords(caption)
        if has_factual:
            logger.info(
                "[RELEVANCE] Factual keywords detected in caption - CHECK REQUIRED"
            )
            return True
        return False

    # ------------------------------------------------------------------
    # Media helpers
    # ------------------------------------------------------------------
    def _extract_key_frame(self, video_path: str) -> str | None:
        try:
            logger.debug("[KEY FRAME] Extracting frame from video...")
            clip = VideoFileClip(video_path)
            middle_time = clip.duration / 2
            frame = clip.get_frame(middle_time)

            img = Image.fromarray(frame)
            temp_path = (
                video_path.replace(".mp4", "_keyframe.jpg")
                .replace(".mov", "_keyframe.jpg")
                .replace(".avi", "_keyframe.jpg")
                .replace(".webm", "_keyframe.jpg")
            )
            img.save(temp_path, "JPEG", quality=85)
            clip.close()

            logger.debug(f"[KEY FRAME] Extracted to: {temp_path}")
            return temp_path
        except Exception as exc:  # pragma: no cover - media edge cases
            logger.error(f"[KEY FRAME] Failed to extract: {exc}")
            return None

    def _optimize_image(self, image_path: str) -> tuple[bytes, str]:
        with open(image_path, "rb") as file_handle:
            image_data = file_handle.read()

        mime_type, _ = mimetypes.guess_type(image_path)
        mime_type = mime_type or "image/jpeg"

        logger.debug(
            f"[GEMINI OPTIMIZE] Using client-optimized image ({len(image_data) / 1024:.2f} KB)"
        )
        return image_data, mime_type

    # ------------------------------------------------------------------
    # Utility hooks exposed for other services (backwards-compat)
    # ------------------------------------------------------------------
    @property
    def prompt_loader(self) -> Callable[..., str] | None:
        return get_prompt


__all__ = [
    "GeminiBaseService",
    "MAX_IMAGE_SIZE_MB",
    "MAX_VIDEO_SIZE_MB",
]
