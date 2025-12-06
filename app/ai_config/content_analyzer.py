"""
Content Complexity Analyzer for Smart Model Selection

Analyzes content to determine complexity level, enabling intelligent
routing to appropriate Gemini models based on content characteristics.
"""

import logging
import re

logger = logging.getLogger(__name__)


class ContentComplexityAnalyzer:
    """
    Analyzes content complexity to enable smart model selection.

    Complexity is determined by multiple factors:
    - Text length (word count)
    - Presence of verifiable claims (statistics, facts, news)
    - Image/video presence and extracted text
    - Content nature (personal vs factual)
    """

    # Keywords that indicate verifiable claims
    CLAIM_KEYWORDS = [
        "statistics",
        "study",
        "research",
        "percent",
        "%",
        "government",
        "report",
        "official",
        "breaking",
        "announced",
        "confirmed",
        "data",
        "survey",
        "according to",
        "scientists",
        "experts",
        "gdp",
        "inflation",
        "economy",
        "election",
        "minister",
        "president",
        "court",
        "law",
    ]

    # Keywords that indicate personal/opinion content
    PERSONAL_KEYWORDS = [
        "i",
        "my",
        "me",
        "mine",
        "myself",
        "just",
        "feeling",
        "love",
        "hate",
        "think",
        "believe",
        "opinion",
        "feel",
        "personal",
        "diary",
        "mood",
    ]

    # Complexity weights for scoring
    WEIGHTS = {
        "text_length": 1.0,
        "claim_indicators": 2.0,
        "image_complexity": 1.0,
        "personal_content": -1.0,  # Negative weight for personal content
    }

    @classmethod
    def analyze(
        cls,
        caption: str = "",
        extracted_text: str = "",
        image_present: bool = False,
        video_present: bool = False,
    ) -> str:
        """
        Analyze content and return complexity level.

        Args:
            caption: Post/reel caption text
            extracted_text: OCR/speech extracted text
            image_present: Whether content has images
            video_present: Whether content is a video

        Returns:
            str: Complexity level - 'simple', 'medium', or 'complex'
        """
        score = 0
        total_text = f"{caption} {extracted_text}".strip()

        # Factor 1: Text Length Analysis
        word_count = len(total_text.split())
        logger.debug(f"[COMPLEXITY] Word count: {word_count}")

        if word_count < 20:
            text_score = 0  # Very short - likely simple
        elif word_count < 100:
            text_score = 1  # Medium length
        elif word_count < 300:
            text_score = 2  # Long content
        else:
            text_score = 3  # Very long - likely detailed/complex

        score += text_score * cls.WEIGHTS["text_length"]

        # Factor 2: Claim Indicators
        lower_text = total_text.lower()
        claim_count = sum(1 for keyword in cls.CLAIM_KEYWORDS if keyword in lower_text)

        if claim_count > 0:
            claim_score = min(claim_count, 3)  # Cap at 3
            score += claim_score * cls.WEIGHTS["claim_indicators"]
            logger.debug(f"[COMPLEXITY] Found {claim_count} claim indicators")

        # Factor 3: Image/Video Complexity
        if image_present or video_present:
            if extracted_text:
                # Has extracted text = complex image/video
                media_score = 2
            else:
                # Simple image/video (no text)
                media_score = 1

            score += media_score * cls.WEIGHTS["image_complexity"]
            logger.debug(f"[COMPLEXITY] Media complexity score: {media_score}")

        # Factor 4: Personal Content Detection (reduces complexity)
        caption_words = caption.lower().split()
        personal_count = sum(
            1 for word in caption_words if word in cls.PERSONAL_KEYWORDS
        )

        if personal_count > 0:
            personal_score = min(personal_count, 2)  # Cap at 2
            score += personal_score * cls.WEIGHTS["personal_content"]
            logger.debug(f"[COMPLEXITY] Personal content indicators: {personal_count}")

        # Factor 5: Statistical/Numerical Data
        number_pattern = r"\d+\.?\d*\s*%|\d+\s*percent"
        numbers_found = re.findall(number_pattern, lower_text)
        if numbers_found:
            score += 1.5  # Statistical data increases complexity
            logger.debug(
                f"[COMPLEXITY] Found numerical data: {len(numbers_found)} instances"
            )

        # Classification based on final score
        if score <= 1.0:
            complexity = "simple"
        elif score <= 4.0:
            complexity = "medium"
        else:
            complexity = "complex"

        logger.info(
            f"[COMPLEXITY] Score: {score:.2f} → {complexity.upper()} "
            f"(words={word_count}, claims={claim_count}, personal={personal_count})"
        )

        return complexity

    @classmethod
    def get_complexity_details(
        cls,
        caption: str = "",
        extracted_text: str = "",
        image_present: bool = False,
        video_present: bool = False,
    ) -> dict:
        """
        Get detailed complexity analysis with breakdown.

        Returns:
            dict: Detailed analysis including scores and factors
        """
        total_text = f"{caption} {extracted_text}".strip()
        word_count = len(total_text.split())
        lower_text = total_text.lower()

        claim_count = sum(1 for kw in cls.CLAIM_KEYWORDS if kw in lower_text)
        personal_count = sum(
            1 for word in caption.lower().split() if word in cls.PERSONAL_KEYWORDS
        )
        numbers = re.findall(r"\d+\.?\d*\s*%|\d+\s*percent", lower_text)

        complexity = cls.analyze(caption, extracted_text, image_present, video_present)

        return {
            "complexity": complexity,
            "word_count": word_count,
            "claim_indicators": claim_count,
            "personal_indicators": personal_count,
            "numerical_data": len(numbers),
            "has_media": image_present or video_present,
            "has_extracted_text": bool(extracted_text),
            "factors": {
                "text_length": "short"
                if word_count < 20
                else "medium"
                if word_count < 100
                else "long",
                "has_claims": claim_count > 0,
                "is_personal": personal_count > 0,
                "has_statistics": len(numbers) > 0,
            },
        }
