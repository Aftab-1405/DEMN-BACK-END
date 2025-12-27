import base64
import logging
from typing import Any

from .base import GeminiBaseService
from .dependencies import APIRateLimiter

logger = logging.getLogger(__name__)


class CaptionRelevanceChecker:
    """Ensures captions align with underlying media content."""

    def __init__(self, service: GeminiBaseService) -> None:
        self.service = service

    def verify_content_caption_relevance(
        self,
        media_path: str,
        media_type: str,
        caption: str | None,
        extracted_text: str | None,
    ) -> dict[str, Any]:
        try:
            logger.info("[RELEVANCE CHECK] Analyzing content-caption relevance...")

            if media_type == "image":
                media_data, mime_type = self.service._optimize_image(media_path)
            else:
                key_frame_path = self.service._extract_key_frame(media_path)
                if key_frame_path:
                    media_data, mime_type = self.service._optimize_image(key_frame_path)
                else:
                    return {
                        "relevant": False,
                        "confidence": "low",
                        "risk_level": "medium",
                        "mismatch_type": "unknown",
                        "explanation": "Could not extract video frame for analysis",
                    }

            media_base64 = base64.b64encode(media_data).decode("utf-8")
            extracted_text_str = extracted_text or "NONE - No text/speech in media"

            # Get system instruction and user content separately
            system_instruction = self.service._resolve_system_instruction("content_caption_relevance")
            user_content = self.service._resolve_prompt(
                "content_caption_relevance",
                media_type=media_type,
                extracted_text=extracted_text_str,
                caption=caption,
            )

            estimated_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=user_content, image_count=1, expected_output=300
                )
                if APIRateLimiter
                else 1200
            )

            def run_with_model(active_model: str):
                from google.genai import types

                logger.info(f"[RELEVANCE CHECK] Using model '{active_model}'")
                
                # Build config with system instruction
                config = types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.1,
                )
                
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=[
                        {
                            "parts": [
                                {"text": user_content},
                                {
                                    "inline_data": {
                                        "mime_type": mime_type,
                                        "data": media_base64,
                                    }
                                },
                            ]
                        }
                    ],
                    config=config,
                    estimated_tokens=estimated_tokens,
                    model_name=active_model,
                )

            response = self.service._execute_with_model_failover(
                "relevance_check", run_with_model
            )

            result = self.service._extract_json(response.text)
            if result:
                logger.info(
                    f"[RELEVANCE CHECK] Result: relevant={result.get('relevant')}, Risk: {result.get('risk_level')}"
                )
                logger.info(f"[RELEVANCE CHECK] {result.get('explanation')}")
                return result

            logger.warning(
                "[RELEVANCE CHECK] AI analysis failed, flagging for manual review"
            )
            return {
                "relevant": False,
                "confidence": "low",
                "risk_level": "medium",
                "mismatch_type": "unknown",
                "explanation": "AI analysis failed, manual review needed",
            }

        except Exception as exc:  # pragma: no cover - API edge cases
            logger.error(f"[RELEVANCE CHECK ERROR] {exc}")
            return {
                "relevant": False,
                "confidence": "low",
                "risk_level": "medium",
                "mismatch_type": "unknown",
                "explanation": f"Relevance check failed: {exc}",
            }
