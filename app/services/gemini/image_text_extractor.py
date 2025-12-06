import base64
import logging
from typing import Any

from .base import GeminiBaseService
from .dependencies import APIRateLimiter

logger = logging.getLogger(__name__)


class ImageTextExtractor:
    """Handles Gemini-based text extraction for images."""

    def __init__(self, service: GeminiBaseService) -> None:
        self.service = service

    def extract_text_from_image(self, image_path: str) -> dict[str, Any]:
        try:
            logger.info(f"[GEMINI] Processing image: {image_path}")
            image_data, mime_type = self.service._optimize_image(image_path)
            image_base64 = base64.b64encode(image_data).decode("utf-8")

            # Use centralized prompt - single source of truth
            prompt = self.service._resolve_prompt("text_extraction")

            estimated_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=prompt, image_count=1, expected_output=500
                )
                if APIRateLimiter
                else 1000
            )

            def run_with_model(active_model: str):
                logger.info(
                    f"[GEMINI] Using model '{active_model}' for text extraction"
                )
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=[
                        {
                            "parts": [
                                {"text": prompt},
                                {
                                    "inline_data": {
                                        "mime_type": mime_type,
                                        "data": image_base64,
                                    }
                                },
                            ]
                        }
                    ],
                    estimated_tokens=estimated_tokens,
                    model_name=active_model,
                )

            response = self.service._execute_with_model_failover(
                "text_extraction", run_with_model
            )

            if not response.text:
                return {"success": True, "extracted_text": "", "has_text": False}

            extracted_text = response.text.strip()
            if extracted_text == "NO_TEXT_FOUND":
                return {"success": True, "extracted_text": "", "has_text": False}

            return {
                "success": True,
                "extracted_text": extracted_text,
                "has_text": bool(extracted_text),
            }

        except Exception as exc:  # pragma: no cover - API edge cases
            logger.error(f"[GEMINI ERROR] extract_text_from_image failed: {exc}")
            return {
                "success": False,
                "error": str(exc),
                "extracted_text": "",
                "has_text": False,
            }
