"""
AI-Powered Comment Suggestion Service
Generates natural, contextual comment suggestions in Indian English with emojis
"""

import logging
import os

from google import genai

logger = logging.getLogger(__name__)

# Import prompt management
try:
    from app.prompts import get_prompt
except ImportError:
    logger.error(
        "[COMMENT_SUGGESTION] Failed to import prompt management - prompts will not work"
    )
    get_prompt = None


DEFAULT_REEL_SUGGESTIONS = [
    "Ekdum dhaasu! 🔥😍",
    "This is amazing yaar! 🌟💯",
    "Loved it! Keep it up! 👏✨",
    "Bahut badiya! 🥰🙌",
    "Kya baat hai! 💖👌",
]

DEFAULT_POST_SUGGESTIONS = [
    "Beautiful capture! 📸✨",
    "Kya baat hai! 🔥👌",
    "Ekdum mast! 😍💯",
    "This is so good! 🌟❤️",
    "Bahut accha! Keep sharing! 🙌😊",
]


def get_default_comment_suggestions(content_type: str) -> list[str]:
    """Return fallback comment suggestions for the given content type."""

    if content_type == "reel":
        return list(DEFAULT_REEL_SUGGESTIONS)
    return list(DEFAULT_POST_SUGGESTIONS)


class CommentSuggestionService:
    """Service for generating AI-powered comment suggestions"""

    def __init__(self):
        """Initialize Gemini AI for comment suggestions"""
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            logger.error("GEMINI_API_KEY not configured for comment suggestions")
            raise ValueError("GEMINI_API_KEY is required")

        self.client = genai.Client(api_key=api_key)
        self.model_id = "gemini-2.5-flash"
        logger.info(f"Comment suggestion service initialized with {self.model_id}")

    def generate_suggestions(
        self, content_caption: str, content_type: str = "post"
    ) -> list[str]:
        """
        Generate comment suggestions based on content

        Args:
            content_caption: The caption/description of the post/reel
            content_type: 'post' or 'reel'

        Returns:
            List of 5 comment suggestions in natural Indian English with emojis
        """
        if not content_caption or len(content_caption.strip()) == 0:
            # Default suggestions for content without caption
            return get_default_comment_suggestions(content_type)

        try:
            # Use centralized prompt - single source of truth
            if not get_prompt:
                raise RuntimeError(
                    "Prompts package not available - cannot generate suggestions"
                )

            prompt = get_prompt(
                "comment_suggestion",
                content_type=content_type,
                content_type_capitalized=content_type.capitalize(),
                content_caption=content_caption,
            )

            response = self.client.models.generate_content(
                model=self.model_id, contents=[{"parts": [{"text": prompt}]}]
            )

            # Parse JSON response
            import json

            result_text = response.text.strip()

            # Remove markdown code blocks if present
            if result_text.startswith("```"):
                result_text = result_text.split("```")[1]
                if result_text.startswith("json"):
                    result_text = result_text[4:]

            suggestions = json.loads(result_text.strip())

            # Validate we got a list
            if not isinstance(suggestions, list) or len(suggestions) == 0:
                logger.warning("AI returned invalid format, using defaults")
                return get_default_comment_suggestions(content_type)

            logger.info(f"Generated {len(suggestions)} comment suggestions")
            return suggestions[:5]  # Return max 5

        except Exception as e:
            logger.error(f"Error generating comment suggestions: {str(e)}")
            return get_default_comment_suggestions(content_type)


# Global instance
_suggestion_service = None


def get_suggestion_service():
    """Get or create comment suggestion service instance"""
    global _suggestion_service
    if _suggestion_service is None:
        try:
            _suggestion_service = CommentSuggestionService()
        except Exception as e:
            logger.error(f"Failed to initialize comment suggestion service: {str(e)}")
            _suggestion_service = None
    return _suggestion_service
