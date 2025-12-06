from collections.abc import Sequence
from typing import Any

from .base import GeminiBaseService
from .content_classifier import ContentClassifier
from .content_search import ContentSearch
from .holistic_verifier import HolisticVerifier
from .image_text_extractor import ImageTextExtractor
from .relevance_checker import CaptionRelevanceChecker
from .speech_extractor import SpeechExtractor


class GeminiService(GeminiBaseService):
    """High-level facade for all Gemini-powered workflows."""

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key)
        self._image_text_extractor = ImageTextExtractor(self)
        self._speech_extractor = SpeechExtractor(self)
        self._classifier = ContentClassifier(self)
        self._verifier = HolisticVerifier(self)
        self._relevance_checker = CaptionRelevanceChecker(self)
        self._search = ContentSearch(self)

    # ------------------------------------------------------------------
    # Media extraction
    # ------------------------------------------------------------------
    def extract_text_from_image(self, image_path: str) -> dict[str, Any]:
        return self._image_text_extractor.extract_text_from_image(image_path)

    def extract_speech_from_video_file(self, video_path: str) -> dict[str, Any]:
        return self._speech_extractor.extract_speech_from_video_file(video_path)

    # ------------------------------------------------------------------
    # Classification & verification
    # ------------------------------------------------------------------
    def classify_content_nature(
        self, caption: str | None, extracted_text: str | None
    ) -> dict[str, Any]:
        return self._classifier.classify_content_nature(caption, extracted_text)

    def verify_holistic_content(self, text: str) -> dict[str, Any]:
        return self._verifier.verify_holistic_content(text)

    def verify_content_caption_relevance(
        self,
        media_path: str,
        media_type: str,
        caption: str | None,
        extracted_text: str | None,
    ) -> dict[str, Any]:
        return self._relevance_checker.verify_content_caption_relevance(
            media_path, media_type, caption, extracted_text
        )

    # ------------------------------------------------------------------
    # Semantic search
    # ------------------------------------------------------------------
    def search_content(
        self, query: str, content_list: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        return self._search.search_content(query, content_list)


__all__ = ["GeminiService"]
