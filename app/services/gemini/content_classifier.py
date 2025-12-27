import logging
from typing import Any

from .base import GeminiBaseService
from .dependencies import APIRateLimiter

logger = logging.getLogger(__name__)


class ContentClassifier:
    """Classifies whether content is personal or factual."""

    def __init__(self, service: GeminiBaseService) -> None:
        self.service = service

    def classify_content_nature(
        self, caption: str | None, extracted_text: str | None
    ) -> dict[str, Any]:
        try:
            caption_str = caption or "No caption provided."
            extracted_str = extracted_text or "No text found in media."

            try:
                logger.info("[GEMINI V2] Classifying content nature (Strict)...")
                logger.info(f"[GEMINI V2]   Media Text: {extracted_str[:100]}...")
                logger.info(f"[GEMINI V2]   Caption:    {caption_str[:100]}...")
            except UnicodeEncodeError:  # pragma: no cover - logging safety
                logger.info(
                    "[GEMINI V2] Classifying content nature: (contains non-ascii chars)"
                )

            # Get system instruction and user content separately
            system_instruction = self.service._resolve_system_instruction("content_classification")
            user_content = self.service._resolve_prompt(
                "content_classification",
                extracted_text=extracted_str,
                caption=caption_str,
            )

            estimated_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=user_content, image_count=0, expected_output=200
                )
                if APIRateLimiter
                else 1000
            )

            def run_with_model(active_model: str):
                from google.genai import types

                logger.info(f"[GEMINI] Using model '{active_model}' for classification")
                
                # Build config with system instruction
                config = types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.0,
                )
                
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=user_content,
                    config=config,
                    estimated_tokens=estimated_tokens,
                    model_name=active_model,
                )

            response = self.service._execute_with_model_failover(
                "classification", run_with_model
            )

            result = self.service._extract_json(response.text)
            if result and "nature" in result:
                logger.info(
                    f"[GEMINI V2] Classification: {result['nature']}. Reason: {result['reason']}"
                )
                return {"success": True, "nature": result["nature"]}

            logger.warning(
                "[GEMINI WARNING] Classification failed, defaulting to 'factual'"
            )
            return {
                "success": False,
                "error": "Classification failed",
                "nature": "factual",
            }

        except Exception as exc:  # pragma: no cover - API edge cases
            logger.error(f"[GEMINI ERROR] classify_content_nature failed: {exc}")
            return {"success": False, "error": str(exc), "nature": "factual"}
