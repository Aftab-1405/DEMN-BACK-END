"""
Gemini-backed content moderation helper that leverages Google’s built-in
Safety/Moderation filters instead of custom prompts.
"""

import base64
import io
import json
import logging
import mimetypes
import os

from google import genai
from google.genai.types import (
    GenerateContentConfig,
    HarmBlockThreshold,
    HarmCategory,
    HarmProbability,
    SafetySetting,
)

logger = logging.getLogger(__name__)

# Import prompt management
try:
    from app.prompts import get_prompt
except ImportError:
    logger.error(
        "[MODERATION] Failed to import prompt management - prompts will not work"
    )
    get_prompt = None

CATEGORY_TO_VIOLATION = {
    HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: "explicit_sexual_content",
    HarmCategory.HARM_CATEGORY_HATE_SPEECH: "hate_speech",
    HarmCategory.HARM_CATEGORY_HARASSMENT: "harassment",
    HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: "dangerous_content",
}

PROBABILITY_TO_SEVERITY = {
    HarmProbability.HARM_PROBABILITY_UNSPECIFIED: "none",
    HarmProbability.NEGLIGIBLE: "none",
    HarmProbability.LOW: "low",
    HarmProbability.MEDIUM: "medium",
    HarmProbability.HIGH: "high",
}

SEVERITY_ORDER = ["none", "low", "medium", "high"]

DEFAULT_SAFETY_SETTINGS = [
    SafetySetting(
        category=HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    SafetySetting(
        category=HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    SafetySetting(
        category=HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
    SafetySetting(
        category=HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
    ),
]


def normalize_violations(violations: list[str]) -> list[str]:
    """Keep violation values unique and sanitized for frontend use."""
    if not violations:
        return []

    normalized = []
    seen = set()
    for violation in violations:
        token = (violation or "").lower().replace(" ", "_")
        if token and token not in seen:
            normalized.append(token)
            seen.add(token)
    return normalized


class ContentModerationService:
    """Wrapper that drives Gemini’s moderation filters for text + media."""

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            logger.error("GEMINI_API_KEY not configured for content moderation")
            raise ValueError("GEMINI_API_KEY is required")

        self.client = genai.Client(api_key=api_key)
        self.model_id = os.getenv("GEMINI_MODERATION_MODEL", "gemini-2.5-flash-lite")
        self.safety_settings = DEFAULT_SAFETY_SETTINGS
        logger.info("Content moderation service initialized with %s", self.model_id)

    def moderate_text(self, text: str) -> dict:
        if not text or not text.strip():
            return {
                "is_safe": True,
                "violations": [],
                "severity": "none",
                "reason": "No text content provided",
            }

        # Use Gemini safety filters - this is the primary and most reliable method
        # Gemini's safety settings (BLOCK_LOW_AND_ABOVE) should catch explicit content
        parts = [{"text": text.strip()}]
        safety_result = self._moderate_parts(parts, context="text")

        # If safety filters passed, also run profanity check as a secondary validation
        # This helps catch edge cases where safety filters might be too lenient
        if safety_result.get("is_safe", True):
            profanity_result = self.check_profanity(text.strip())
            if profanity_result.get("has_profanity", False):
                violations = safety_result.get("violations", [])
                if "profanity" not in violations:
                    violations.append("profanity")
                violations = normalize_violations(violations)
                return {
                    "is_safe": False,
                    "violations": violations,
                    "severity": "medium",
                    "reason": f"Profanity detected: {', '.join(profanity_result.get('offensive_words', []))}",
                    "safety_ratings": safety_result.get("safety_ratings", []),
                }

        return safety_result

    def moderate_image(self, image_path: str) -> dict:
        try:
            with open(image_path, "rb") as file_handle:
                image_bytes = file_handle.read()
        except OSError as exc:
            logger.error("Failed to read image for moderation: %s", exc)
            return {
                "is_safe": False,
                "violations": ["moderation_error"],
                "severity": "high",
                "reason": f"Unable to read image file: {exc}",
            }

        mime_type, _ = mimetypes.guess_type(image_path)
        if not mime_type or not mime_type.startswith("image/"):
            mime_type = "image/jpeg"

        parts = [
            {
                "inline_data": {
                    "mime_type": mime_type,
                    "data": base64.b64encode(image_bytes).decode("utf-8"),
                }
            }
        ]

        return self._moderate_parts(parts, context="image")

    def moderate_video(self, video_path: str) -> dict:
        try:
            from moviepy.editor import VideoFileClip
            from PIL import Image
        except ImportError as exc:
            logger.error("Video moderation dependencies missing: %s", exc)
            return {
                "is_safe": False,
                "violations": ["moderation_error"],
                "severity": "high",
                "reason": "Video moderation dependencies missing",
            }

        try:
            clip = VideoFileClip(video_path)
            middle_time = clip.duration / 2
            frame = clip.get_frame(middle_time)
            clip.close()

            img = Image.fromarray(frame)
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=85)
            frame_bytes = buffer.getvalue()
        except Exception as exc:
            logger.error("Failed to extract video frame for moderation: %s", exc)
            return {
                "is_safe": False,
                "violations": ["moderation_error"],
                "severity": "high",
                "reason": f"Video moderation check failed: {exc}",
            }

        parts = [
            {
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(frame_bytes).decode("utf-8"),
                }
            }
        ]
        return self._moderate_parts(parts, context="video")

    def check_profanity(self, text: str) -> dict:
        if not text or not text.strip():
            return {
                "has_profanity": False,
                "profanity_count": 0,
                "offensive_words": [],
                "cleaned_text": text or "",
            }

        # Use centralized prompt - single source of truth
        if not get_prompt:
            raise RuntimeError("Prompts package not available - cannot check profanity")

        prompt = get_prompt("profanity_check", text=text)

        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=[{"role": "user", "parts": [{"text": prompt}]}],
                config=GenerateContentConfig(response_mime_type="application/json"),
            )

            result_text = (response.text or "").strip()
            if not result_text and response.candidates:
                parts = response.candidates[0].content.parts
                if parts and parts[0].text:
                    result_text = parts[0].text.strip()

            if result_text.startswith("```"):
                # Handle ```json ... ```
                blocks = result_text.split("```")
                if len(blocks) > 1:
                    result_text = blocks[1].lstrip("json").strip()

            result = json.loads(result_text) if result_text else {}
            return {
                "has_profanity": bool(result.get("has_profanity")),
                "profanity_count": int(result.get("profanity_count", 0)),
                "offensive_words": result.get("offensive_words", []),
                "cleaned_text": result.get("cleaned_text", text),
            }

        except Exception as exc:
            logger.error("Profanity check failed: %s", exc)
            return {
                "has_profanity": False,
                "profanity_count": 0,
                "offensive_words": [],
                "cleaned_text": text,
            }

    def moderate_content(
        self,
        content_type: str,
        content: str,
        image_path: str | None = None,
    ) -> tuple[bool, dict]:
        moderation_report = {
            "content_type": content_type,
            "text_moderation": {},
            "image_moderation": {},
            "overall_decision": "approved",
            "action_required": None,
        }

        if content:
            text_result = self.moderate_text(content)
            moderation_report["text_moderation"] = text_result
            if not text_result.get("is_safe", True):
                moderation_report["overall_decision"] = "rejected"
                moderation_report["action_required"] = text_result.get(
                    "reason", "Remove or edit text content"
                )
                return False, moderation_report

        if image_path:
            image_result = self.moderate_image(image_path)
            moderation_report["image_moderation"] = image_result

            if not image_result.get("is_safe", True):
                moderation_report["overall_decision"] = "rejected"
                moderation_report["action_required"] = image_result.get(
                    "reason", "Remove or replace visual content"
                )
                return False, moderation_report

        return moderation_report["overall_decision"] != "rejected", moderation_report

    def _moderate_parts(self, parts: list[dict], context: str) -> dict:
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=[{"role": "user", "parts": parts}],
                config=self._build_generation_config(),
            )
            return self._parse_safety_response(response, context)
        except Exception as exc:
            logger.error(
                "Gemini moderation request failed (%s): %s", context, exc, exc_info=True
            )
            return {
                "is_safe": False,
                "violations": ["moderation_error"],
                "severity": "high",
                "reason": f"Moderation check failed: {exc}",
            }

    def _build_generation_config(self) -> GenerateContentConfig:
        # Use centralized prompt - single source of truth
        try:
            from app.prompts import get_system_instruction
            system_instruction_text = get_system_instruction("moderation_system_instruction")
        except ImportError:
            if not get_prompt:
                raise RuntimeError(
                    "Prompts package not available - cannot build moderation config"
                )
            system_instruction_text = get_prompt("moderation_system_instruction")

        system_instruction = {
            "role": "system",
            "parts": [{"text": system_instruction_text}],
        }

        return GenerateContentConfig(
            system_instruction=system_instruction,
            safety_settings=self.safety_settings,
            temperature=0,
            top_p=0.1,
            max_output_tokens=32,
            candidate_count=1,
        )

    def _parse_safety_response(self, response, context: str) -> dict:
        # Check if content was blocked at the prompt level first
        if response.prompt_feedback and response.prompt_feedback.block_reason:
            logger.warning(
                "Content blocked at prompt level: %s",
                response.prompt_feedback.block_reason,
            )
            return {
                "is_safe": False,
                "violations": ["unsafe_content"],
                "severity": "high",
                "reason": f"Blocked by Gemini safety: {response.prompt_feedback.block_reason}",
                "safety_ratings": [],
            }

        # Check if no candidates were returned - this often means content was blocked
        if not response.candidates or len(response.candidates) == 0:
            # Even if no candidates, check safety ratings from prompt_feedback
            ratings = self._collect_safety_ratings(response)
            if ratings:
                # If we have ratings, check them
                violations = []
                for rating in ratings:
                    probability = self._as_probability_enum(rating.probability)
                    if rating.blocked or probability in (
                        HarmProbability.LOW,
                        HarmProbability.MEDIUM,
                        HarmProbability.HIGH,
                    ):
                        violation_type = CATEGORY_TO_VIOLATION.get(
                            self._as_category_enum(rating.category),
                            "unsafe_content",
                        )
                        violations.append(violation_type)

                if violations:
                    violations = normalize_violations(violations)
                    return {
                        "is_safe": False,
                        "violations": violations,
                        "severity": "high",
                        "reason": f"Content blocked by safety filters: {', '.join(violations)}",
                        "safety_ratings": [],
                    }
            else:
                # No candidates and no ratings - likely blocked
                return {
                    "is_safe": False,
                    "violations": ["unsafe_content"],
                    "severity": "high",
                    "reason": "Content was blocked by safety filters",
                    "safety_ratings": [],
                }

        ratings = self._collect_safety_ratings(response)
        violations = []
        severity = "none"

        for rating in ratings:
            probability = self._as_probability_enum(rating.probability)
            category = self._as_category_enum(rating.category)
            severity = self._max_severity(
                severity, PROBABILITY_TO_SEVERITY.get(probability, "none")
            )

            # Flag violations if blocked OR if probability is LOW, MEDIUM, or HIGH
            # (since safety settings are BLOCK_LOW_AND_ABOVE)
            if rating.blocked or probability in (
                HarmProbability.LOW,
                HarmProbability.MEDIUM,
                HarmProbability.HIGH,
            ):
                violation_type = CATEGORY_TO_VIOLATION.get(
                    category,
                    "unsafe_content",
                )
                violations.append(violation_type)

        violations = normalize_violations(violations)
        is_safe = len(violations) == 0
        reason = (
            "Content cleared moderation"
            if is_safe
            else f"Detected violations: {', '.join(violations)}"
        )

        return {
            "is_safe": is_safe,
            "violations": violations,
            "severity": severity,
            "reason": reason,
            "safety_ratings": [
                {
                    "category": getattr(rating.category, "value", rating.category),
                    "probability": getattr(
                        rating.probability, "value", rating.probability
                    ),
                    "blocked": bool(rating.blocked),
                }
                for rating in ratings
            ],
        }

    def _collect_safety_ratings(self, response) -> list:
        ratings = []
        if response.prompt_feedback and response.prompt_feedback.safety_ratings:
            ratings.extend(response.prompt_feedback.safety_ratings)

        if response.candidates:
            for candidate in response.candidates:
                if candidate.safety_ratings:
                    ratings.extend(candidate.safety_ratings)
        return ratings

    @staticmethod
    def _max_severity(current: str, new_level: str) -> str:
        if SEVERITY_ORDER.index(new_level) > SEVERITY_ORDER.index(current):
            return new_level
        return current

    @staticmethod
    def _as_probability_enum(probability) -> HarmProbability:
        if isinstance(probability, HarmProbability):
            return probability
        if isinstance(probability, str):
            try:
                return HarmProbability(probability)
            except ValueError:
                return HarmProbability.HARM_PROBABILITY_UNSPECIFIED
        return HarmProbability.HARM_PROBABILITY_UNSPECIFIED

    @staticmethod
    def _as_category_enum(category) -> HarmCategory:
        if isinstance(category, HarmCategory):
            return category
        if isinstance(category, str):
            try:
                return HarmCategory(category)
            except ValueError:
                return HarmCategory.HARM_CATEGORY_UNSPECIFIED
        return HarmCategory.HARM_CATEGORY_UNSPECIFIED


# Global instance
_moderation_service = None


def get_moderation_service():
    """Get or create content moderation service instance."""
    global _moderation_service
    if _moderation_service is None:
        try:
            _moderation_service = ContentModerationService()
        except Exception as exc:
            logger.error("Failed to initialize content moderation service: %s", exc)
            _moderation_service = None
    return _moderation_service
