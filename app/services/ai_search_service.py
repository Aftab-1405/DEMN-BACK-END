import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.models import FactCheck, Post, Reel
from app.services.embedding_service import EmbeddingService
from flask import current_app

logger = logging.getLogger(__name__)

# Import prompt management
try:
    from app.prompts import get_prompt
except ImportError:
    logger.error(
        "[AI_SEARCH] Failed to import prompt management - prompts will not work"
    )
    get_prompt = None


@dataclass
class StructuredIntent:
    content_types: set[str]
    limit: int | None
    order: str
    verification_status: str | None
    processing_status: str | None
    fact_check_status: str | None
    is_edited: bool | None
    date_from: datetime | None
    date_to: datetime | None
    min_likes: int | None
    max_likes: int | None
    min_comments: int | None
    max_comments: int | None
    structured_filters: bool
    applied_filters: list[str]
    semantic_query: str
    semantic_tokens: list[str]
    structured_only: bool


class AiSearchService:
    """
    Encapsulates hybrid (structured + semantic) AI search logic for posts and reels.
    Keeps routes thin and allows reuse from scripts or other surfaces.
    """

    CACHE_TTL = 60
    # STRICT: Higher threshold ensures only semantically relevant results
    # 0.55 keeps recall reasonable but removes most noise
    SIMILARITY_THRESHOLD = 0.55
    # Delta from best match - keeps results very close to top similarity
    DYNAMIC_THRESHOLD_DELTA = 0.07
    # Absolute minimum - nothing below this is considered relevant
    MIN_DYNAMIC_THRESHOLD = 0.50
    MAX_RESULTS = 20
    # Increased candidate pool for comprehensive search
    AI_SEARCH_DEFAULT_CANDIDATE_LIMIT = 500
    STRUCTURED_ONLY_DEFAULT_LIMIT = 20
    # Ratio of keywords that must appear in medium-confidence matches
    MIN_KEYWORD_MATCH_RATIO = 0.6

    # Query expansion - DISABLED by default (causes more harm than good)
    # Only enable for very short ambiguous queries
    ENABLE_QUERY_EXPANSION = False
    QUERY_EXPANSION_CACHE_TTL = 3600
    QUERY_EXPANSION_MIN_LENGTH = 3  # Only expand queries shorter than this

    # Keywords that are purely structural (no semantic meaning for content matching)
    # These should be filtered out when doing keyword validation
    STRUCTURAL_KEYWORDS = {
        # Time/ordering keywords
        "latest",
        "recent",
        "newest",
        "last",
        "top",
        "new",
        "oldest",
        "first",
        "today",
        "yesterday",
        "week",
        "month",
        "year",
        "ago",
        "back",
        "past",
        "this",
        "previous",
        # Content type keywords
        "post",
        "posts",
        "reel",
        "reels",
        "content",
        "items",
        "results",
        "photo",
        "photos",
        "video",
        "videos",
        "image",
        "images",
        "picture",
        "pictures",
        # Connectors and fillers
        "between",
        "from",
        "to",
        "and",
        "before",
        "after",
        "since",
        "range",
        "created",
        "date",
        "status",
        "only",
        "show",
        "me",
        "the",
        "my",
        "all",
        "please",
        "kindly",
        "find",
        "search",
        "look",
        "about",
        "get",
        "give",
        "display",
        "list",
        "fetch",
        "retrieve",
        # Engagement keywords
        "likes",
        "comments",
        "liked",
        "commented",
        "popular",
        "trending",
        # Edit keywords
        "edited",
        "unedited",
        "original",
        "modified",
        # Possessives
        "i",
        "uploaded",
        "posted",
        "shared",
        "made",
        "personal",
        "own",
        "mine",
    }

    # All keywords (structural + semantic) for structured intent parsing
    SEMANTIC_STATUS_KEYWORDS = {
        # Semantic keywords - these ARE important for matching!
        "verified",
        "pending",
        "flagged",
        "approved",
        "disputed",
        "fake",
        "false",
        "misleading",
        "controversial",
        "spam",
        "scam",
        "fraud",
        "debunked",
        "processing",
        "processed",
        "fact",
        "check",
        "checked",
        "unverified",
        "accurate",
        "true",
        "correct",
        "confirmed",
        "misinformation",
        "disinformation",
    }

    # Combined for parsing
    ALL_STRUCTURED_KEYWORDS = STRUCTURAL_KEYWORDS | SEMANTIC_STATUS_KEYWORDS

    PROCESSING_KEYWORDS = {
        "pending": "pending",
        "processing": "processing",
        "classified": "classified",
        "completed": "completed",
        "failed": "failed",
        "error": "error",
        "blocked": "blocked",
    }

    STATUS_KEYWORD_MAPPINGS = [
        ("verified", {"verification": "verified"}),
        ("certified", {"verification": "verified"}),
        ("approved", {"verification": "approved"}),
        ("published", {"verification": "approved"}),
        ("authentic", {"verification": "verified"}),
        ("clean", {"verification": "verified"}),
        ("pending", {"verification": "pending"}),
        ("awaiting", {"verification": "pending"}),
        ("under review", {"verification": "pending"}),
        ("under verification", {"verification": "pending"}),
        ("review", {"verification": "pending"}),
        ("queue", {"verification": "pending"}),
        ("unverified", {"verification": "pending"}),
        ("draft", {"verification": "pending"}),
        ("flagged", {"verification": "flagged"}),
        ("disputed", {"verification": "flagged", "fact_check": "flagged"}),
        ("controversial", {"verification": "flagged", "fact_check": "flagged"}),
        ("fake", {"verification": "flagged", "fact_check": "flagged"}),
        ("false", {"verification": "flagged", "fact_check": "flagged"}),
        ("misleading", {"verification": "flagged", "fact_check": "flagged"}),
        ("fraud", {"verification": "flagged", "fact_check": "flagged"}),
        ("scam", {"verification": "flagged", "fact_check": "flagged"}),
        ("spam", {"verification": "flagged", "fact_check": "flagged"}),
        ("incorrect", {"verification": "flagged", "fact_check": "flagged"}),
        ("needs correction", {"fact_check": "flagged"}),
        ("fact check pending", {"fact_check": "pending"}),
        ("fact check in progress", {"fact_check": "pending"}),
        ("under investigation", {"fact_check": "pending"}),
        ("fact check verified", {"fact_check": "verified"}),
        ("fact check complete", {"fact_check": "completed"}),
        ("fact check completed", {"fact_check": "completed"}),
        ("debunked", {"fact_check": "verified"}),
    ]

    def __init__(
        self,
        *,
        user,
        query: str,
        cache=None,
        cache_key: str | None = None,
        gemini_api_key: str | None = None,
    ):
        if not query or not query.strip():
            raise ValueError("Search query is required")

        self.user = user
        self.query = query.strip()
        self.cache = cache
        self.cache_key = cache_key
        self.cache_hit = False
        self.gemini_api_key = gemini_api_key or current_app.config.get("GEMINI_API_KEY")

        if not self.gemini_api_key:
            raise ValueError("AI service not configured")

    # --------------------------------------------------------------------- #
    # Public API
    # --------------------------------------------------------------------- #

    def run(self) -> tuple[dict, bool]:
        """Execute AI search and return (response_payload, cache_hit)."""
        if self.cache and self.cache_key:
            cached = self.cache.get(self.cache_key)
            if cached:
                self.cache_hit = True
                return cached, True

        intent = self._parse_structured_intent(self.query)
        content_types = intent.content_types or {"post", "reel"}

        if intent.structured_only:
            response = self._run_structured_only(intent, content_types)
        else:
            response = self._run_hybrid_flow(intent, content_types)

        if self.cache and self.cache_key:
            self.cache.set(self.cache_key, response, timeout=self.CACHE_TTL)

        return response, False

    # --------------------------------------------------------------------- #
    # Structured intent parsing
    # --------------------------------------------------------------------- #

    def _parse_structured_intent(self, query: str) -> StructuredIntent:
        # Length guard to prevent ReDoS attacks
        if len(query) > 200:
            # Return minimal intent for suspiciously long queries
            return StructuredIntent(
                content_types=set(),
                limit=None,
                order="desc",
                verification_status=None,
                processing_status=None,
                fact_check_status=None,
                is_edited=None,
                date_from=None,
                date_to=None,
                min_likes=None,
                max_likes=None,
                min_comments=None,
                max_comments=None,
                structured_filters=False,
                applied_filters=[],
                semantic_query=query,
                semantic_tokens=[],
                structured_only=False,
            )

        lowered = query.lower()

        intent = StructuredIntent(
            content_types=set(),
            limit=None,
            order="desc",
            verification_status=None,
            processing_status=None,
            fact_check_status=None,
            is_edited=None,
            date_from=None,
            date_to=None,
            min_likes=None,
            max_likes=None,
            min_comments=None,
            max_comments=None,
            structured_filters=False,
            applied_filters=[],
            semantic_query="",
            semantic_tokens=[],
            structured_only=False,
        )

        if self._contains_phrase(lowered, "reel"):
            intent.content_types.add("reel")
            intent.structured_filters = True
            intent.applied_filters.append("content_type:reel")
        if self._contains_phrase(lowered, "post"):
            intent.content_types.add("post")
            intent.structured_filters = True
            intent.applied_filters.append("content_type:post")

        self._apply_status_keywords(lowered, intent)

        for keyword, status in self.PROCESSING_KEYWORDS.items():
            if self._contains_phrase(lowered, keyword):
                intent.processing_status = status
                intent.structured_filters = True
                self._append_filter(intent, f"processing:{status}")
                break

        if self._contains_phrase(lowered, "edited") and not self._contains_phrase(
            lowered, "not edited"
        ):
            intent.is_edited = True
            intent.structured_filters = True
            self._append_filter(intent, "edited:true")
        elif (
            self._contains_phrase(lowered, "unedited")
            or self._contains_phrase(lowered, "not edited")
            or self._contains_phrase(lowered, "original")
        ):
            intent.is_edited = False
            intent.structured_filters = True
            self._append_filter(intent, "edited:false")

        # SMART LIMIT DETECTION - handles singular vs plural and natural language
        # 1. Explicit number: "latest 5 posts" / "show me 3 reels" → limit = exact number
        explicit_number = re.search(
            r"\b(\d+)\s+(?:post|reel|item|content|result)s?\b",
            lowered,
        )
        if explicit_number:
            intent.limit = int(explicit_number.group(1))
            intent.structured_filters = True
            self._append_filter(intent, f"limit:{intent.limit}")
        # 2. Articles indicating singular: "a post" / "the latest post" / "one reel" → limit = 1
        elif re.search(
            r"(?:a|an|the|one)\s+(?:(?:latest|recent|newest|last|top|first)\s+)?(?:post|reel|item|content)",
            lowered,
        ):
            intent.limit = 1
            intent.structured_filters = True
            self._append_filter(intent, "limit:1 (singular article)")
        # 3. Singular form without article: "latest post" / "recent reel" → limit = 1
        elif re.search(
            r"(?:latest|recent|newest|last|top|first)\s+(?:post|reel|item|content)(?:\s|$)",
            lowered,
        ):
            intent.limit = 1
            intent.structured_filters = True
            self._append_filter(intent, "limit:1 (singular)")
        # 4. Plural without number: "latest posts" / "show me posts" → limit = default
        elif any(
            keyword in lowered for keyword in ["latest", "recent", "newest", "last"]
        ) and any(
            plural in lowered for plural in ["posts", "reels", "items", "contents"]
        ):
            intent.limit = self.STRUCTURED_ONLY_DEFAULT_LIMIT
            intent.structured_filters = True
            self._append_filter(
                intent, f"limit:{self.STRUCTURED_ONLY_DEFAULT_LIMIT} (plural)"
            )
        # 5. Generic request: "latest" / "recent" without explicit singular/plural
        elif any(
            keyword in lowered for keyword in ["latest", "recent", "newest", "last"]
        ):
            intent.limit = self.STRUCTURED_ONLY_DEFAULT_LIMIT
            intent.structured_filters = True
            self._append_filter(intent, f"limit:{self.STRUCTURED_ONLY_DEFAULT_LIMIT}")

        if "oldest" in lowered or "first" in lowered:
            intent.order = "asc"
            intent.structured_filters = True
            self._append_filter(intent, "order:asc")
        elif any(
            keyword in lowered for keyword in ["latest", "recent", "newest", "last"]
        ):
            intent.order = "desc"
            intent.structured_filters = True
            self._append_filter(intent, "order:desc")

        numeric_range_match = re.search(
            r"(?:between|from)\s+(\d{4}-\d{2}-\d{2})\s+(?:to|and)\s+(\d{4}-\d{2}-\d{2})",
            lowered,
        )
        human_range_match = re.search(
            r"(?:between|from)\s+(\d{1,2}\s+[a-z]{3,9}\s+\d{4})\s+(?:to|and)\s+(\d{1,2}\s+[a-z]{3,9}\s+\d{4})",
            lowered,
        )

        active_range = numeric_range_match or human_range_match
        if active_range:
            intent.date_from = self._safe_parse_date(active_range.group(1))
            intent.date_to = self._safe_parse_date(active_range.group(2))
            intent.structured_filters = True
            self._append_filter(intent, "date_range:explicit")

        after_match = re.search(r"(?:after|since)\s+(\d{4}-\d{2}-\d{2})", lowered)
        if after_match:
            parsed = self._safe_parse_date(after_match.group(1))
            if parsed:
                intent.date_from = parsed
                intent.structured_filters = True
                self._append_filter(intent, "date_from")

        before_match = re.search(r"(?:before)\s+(\d{4}-\d{2}-\d{2})", lowered)
        if before_match:
            parsed = self._safe_parse_date(before_match.group(1))
            if parsed:
                intent.date_to = parsed
                intent.structured_filters = True
                self._append_filter(intent, "date_to")

        self._apply_relative_window(intent, lowered)
        self._apply_numeric_relative_window(intent, lowered)
        self._detect_count_filters(intent, lowered)

        tokens = re.findall(r"\b[\w-]+\b", lowered)
        semantic_tokens = [
            token
            for token in tokens
            if token not in self.ALL_STRUCTURED_KEYWORDS and len(token) > 2
        ]
        semantic_tokens = list(dict.fromkeys(semantic_tokens))
        intent.semantic_tokens = semantic_tokens
        intent.semantic_query = " ".join(semantic_tokens).strip()

        if intent.structured_filters and not intent.semantic_query:
            intent.structured_only = True

        return intent

    @staticmethod
    def _safe_parse_date(token: str) -> datetime | None:
        if not token:
            return None

        token = token.strip()
        parsers = [
            "%Y-%m-%d",
            "%d %b %Y",
            "%d %B %Y",
            "%d-%b-%Y",
            "%d-%B-%Y",
        ]

        for fmt in parsers:
            try:
                return datetime.strptime(token, fmt)
            except ValueError:
                continue

        # Try fallback: replace multiple spaces and capitalize month names
        try:
            normalized = re.sub(r"\s+", " ", token).title()
            return datetime.strptime(normalized, "%d %B %Y")
        except ValueError:
            return None

    def _apply_relative_window(self, intent: StructuredIntent, lowered: str):
        """
        Handle natural language time expressions.
        Supports: today, yesterday, this week, last week, this month, last month,
                  last 24 hours, past N hours/days/weeks/months
        """
        now = datetime.now(timezone.utc)
        today_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)

        # === TODAY ===
        if (
            "today" in lowered
            or "uploaded today" in lowered
            or "posted today" in lowered
        ):
            intent.date_from = today_start
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:today")
            return  # Return early to avoid multiple matches

        # === YESTERDAY ===
        if "yesterday" in lowered:
            yesterday_start = today_start - timedelta(days=1)
            intent.date_from = yesterday_start
            intent.date_to = today_start
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:yesterday")
            return

        # === THIS WEEK (current week starting Monday) ===
        if "this week" in lowered:
            # Get Monday of current week
            days_since_monday = now.weekday()
            week_start = today_start - timedelta(days=days_since_monday)
            intent.date_from = week_start
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:this_week")
            return

        # === LAST WEEK ===
        if "last week" in lowered:
            intent.date_from = now - timedelta(days=7)
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:last_week")
            return

        # === THIS MONTH ===
        if "this month" in lowered:
            month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
            intent.date_from = month_start
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:this_month")
            return

        # === LAST MONTH ===
        if "last month" in lowered:
            intent.date_from = now - timedelta(days=30)
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:last_month")
            return

        # === LAST 24 HOURS ===
        if "last 24 hours" in lowered or "past 24 hours" in lowered:
            intent.date_from = now - timedelta(hours=24)
            intent.structured_filters = True
            self._append_filter(intent, "relative_range:last_24h")
            return

        # === N DAYS AGO / BACK ===
        days_ago_match = re.search(r"(\d+)\s*days?\s*(?:ago|back)", lowered)
        if days_ago_match:
            days = int(days_ago_match.group(1))
            target_date = today_start - timedelta(days=days)
            # Set a window around that day
            intent.date_from = target_date
            intent.date_to = target_date + timedelta(days=1)
            intent.structured_filters = True
            self._append_filter(intent, f"relative_point:{days}_days_ago")
            return

    def _apply_numeric_relative_window(self, intent: StructuredIntent, lowered: str):
        now = datetime.now(timezone.utc)
        patterns = [
            (r"last\s+(\d+)\s+(day|days|week|weeks|month|months|hour|hours)", "range"),
            (
                r"(\d+)\s+(day|days|week|weeks|month|months|hour|hours)\s+(ago|back|before|prior)",
                "point",
            ),
        ]

        def _unit_to_delta(count: int, unit: str):
            unit = unit.rstrip("s")
            if unit == "day":
                return timedelta(days=count)
            if unit == "week":
                return timedelta(weeks=count)
            if unit == "month":
                # Approximate month as 30 days
                return timedelta(days=30 * count)
            if unit == "hour":
                return timedelta(hours=count)
            return timedelta(days=count)

        for pattern, mode in patterns:
            match = re.search(pattern, lowered)
            if not match:
                continue
            value = int(match.group(1))
            unit = match.group(2)
            delta = _unit_to_delta(value, unit)

            if mode == "range":
                intent.date_from = now - delta
                intent.structured_filters = True
                self._append_filter(
                    intent, f"relative_range:last_{value}_{unit.rstrip('s')}"
                )
            else:
                end = now - delta
                start = end - _unit_to_delta(1, unit)
                intent.date_from = start
                intent.date_to = end
                intent.structured_filters = True
                self._append_filter(
                    intent, f"relative_point:{value}_{unit.rstrip('s')}"
                )
            break

    def _detect_count_filters(self, intent: StructuredIntent, lowered: str):
        patterns = [
            (r"(?:more than|over|greater than|at least)\s+(\d+)\s+likes", "min_likes"),
            (r"(?:less than|under|at most)\s+(\d+)\s+likes", "max_likes"),
            (
                r"(?:more than|over|greater than|at least)\s+(\d+)\s+comments",
                "min_comments",
            ),
            (r"(?:less than|under|at most)\s+(\d+)\s+comments", "max_comments"),
        ]

        for pattern, field in patterns:
            match = re.search(pattern, lowered)
            if match:
                value = int(match.group(1))
                setattr(intent, field, value)
                intent.structured_filters = True
                self._append_filter(intent, f"{field}:{value}")

    def _apply_status_keywords(self, lowered: str, intent: StructuredIntent):
        for keyword, mapping in self.STATUS_KEYWORD_MAPPINGS:
            if self._contains_phrase(lowered, keyword):
                verification_value = mapping.get("verification")
                fact_check_value = mapping.get("fact_check")

                if verification_value and not intent.verification_status:
                    intent.verification_status = verification_value
                    intent.structured_filters = True
                    self._append_filter(intent, f"verification:{verification_value}")

                if fact_check_value and not intent.fact_check_status:
                    intent.fact_check_status = fact_check_value
                    intent.structured_filters = True
                    self._append_filter(intent, f"fact_check:{fact_check_value}")

    @staticmethod
    def _contains_phrase(text: str, phrase: str) -> bool:
        if not phrase:
            return False
        pattern = r"\b" + re.escape(phrase) + r"\b"
        return re.search(pattern, text) is not None

    @staticmethod
    def _append_filter(intent: StructuredIntent, label: str):
        if label not in intent.applied_filters:
            intent.applied_filters.append(label)

    # --------------------------------------------------------------------- #
    # Structured-only handling
    # --------------------------------------------------------------------- #

    def _run_structured_only(
        self, intent: StructuredIntent, content_types: set[str]
    ) -> dict:
        results = self._fetch_structured_results(intent, content_types)
        return {
            "results": results,
            "query": self.query,
            "total": len(results),
            "search_method": "structured_filters",
            "structured_filters": intent.applied_filters,
            "scope": sorted(content_types),
            "message": "Structured filters applied without semantic ranking.",
        }

    def _fetch_structured_results(
        self, intent: StructuredIntent, content_types: set[str]
    ) -> list[dict]:
        combined = []
        limit_value = intent.limit or self.STRUCTURED_ONLY_DEFAULT_LIMIT

        if "post" in content_types:
            posts = self._build_content_query(
                Post, intent, require_embeddings=False, candidate_limit=limit_value
            ).all()
            for post in posts:
                fact_check = post.fact_checks.order_by(
                    FactCheck.created_at.desc()
                ).first()
                if not self._fact_check_matches(intent, fact_check):
                    continue
                combined.append(
                    {
                        "created_at": post.created_at or datetime.min,
                        "payload": {
                            **post.to_dict(fact_check=fact_check),
                            "content_type": "post",
                        },
                    }
                )

        if "reel" in content_types:
            reels = self._build_content_query(
                Reel, intent, require_embeddings=False, candidate_limit=limit_value
            ).all()
            for reel in reels:
                fact_check = reel.fact_checks.order_by(
                    FactCheck.created_at.desc()
                ).first()
                if not self._fact_check_matches(intent, fact_check):
                    continue
                combined.append(
                    {
                        "created_at": reel.created_at or datetime.min,
                        "payload": {
                            **reel.to_dict(fact_check=fact_check),
                            "content_type": "reel",
                        },
                    }
                )

        reverse = intent.order != "asc"
        combined.sort(key=lambda item: item["created_at"], reverse=reverse)
        trimmed_payloads = [item["payload"] for item in combined[:limit_value]]

        for idx, payload in enumerate(trimmed_payloads, start=1):
            payload["structured_rank"] = idx

        return trimmed_payloads

    # --------------------------------------------------------------------- #
    # Hybrid flow
    # --------------------------------------------------------------------- #

    def _run_hybrid_flow(
        self, intent: StructuredIntent, content_types: set[str]
    ) -> dict:
        embedding_service = self._load_embedding_service()
        semantic_query = intent.semantic_query or self.query

        # OPTIMIZATION: Expand query with synonyms and related terms
        original_semantic_query = semantic_query
        semantic_query = self._expand_query_with_gemini(semantic_query)

        query_embedding = embedding_service.generate_query_embedding(semantic_query)
        if not query_embedding:
            raise RuntimeError("Failed to generate query embedding")

        posts_with_embeddings, reels_with_embeddings = self._get_embeddings_for_content(
            intent, content_types
        )

        if not posts_with_embeddings and not reels_with_embeddings:
            message = (
                "No content matched the structured filters you provided."
                if intent.structured_filters
                else "No content with embeddings found. Embeddings are generated in background."
            )
            return {
                "results": [],
                "query": self.query,
                "total": 0,
                "message": message,
                "search_method": "hybrid_structured_semantic"
                if intent.structured_filters
                else "vector_embeddings",
                "structured_filters": intent.applied_filters,
                "scope": sorted(content_types),
            }

        content_embeddings = self._prepare_embeddings(
            posts_with_embeddings, reels_with_embeddings
        )

        if not content_embeddings:
            return {
                "results": [],
                "query": self.query,
                "total": 0,
                "message": "No valid embeddings found for the filtered content",
                "search_method": "hybrid_structured_semantic"
                if intent.structured_filters
                else "vector_embeddings",
                "structured_filters": intent.applied_filters,
                "scope": sorted(content_types),
            }

        similarities = embedding_service.batch_similarity_search(
            query_embedding, content_embeddings
        )
        top_results = [
            (content_id, content_type, similarity)
            for content_id, content_type, similarity in similarities
            if similarity >= self.SIMILARITY_THRESHOLD
        ][: self.MAX_RESULTS]

        top_results = self._apply_dynamic_similarity_cutoff(top_results)

        if not top_results:
            return {
                "results": [],
                "query": self.query,
                "total": 0,
                "message": "No relevant results found for this query",
                "search_method": "hybrid_structured_semantic"
                if intent.structured_filters
                else "vector_embeddings",
                "similarity_threshold": self.SIMILARITY_THRESHOLD,
                "structured_filters": intent.applied_filters,
                "scope": sorted(content_types),
            }

        results = self._hydrate_results(top_results, intent)
        # Pass expanded_query to keyword filter for better validation
        results = self._filter_results_by_keywords(
            results,
            intent.semantic_tokens,
            expanded_query=semantic_query
            if semantic_query != original_semantic_query
            else None,
        )

        response = {
            "results": results,
            "query": self.query,
            "semantic_query_used": semantic_query,
            "total": len(results),
            "search_method": "hybrid_structured_semantic"
            if intent.structured_filters
            else "vector_embeddings",
            "similarity_threshold": self.SIMILARITY_THRESHOLD,
            "structured_filters": intent.applied_filters,
            "scope": sorted(content_types),
            "optimization_stats": {
                "total_with_embeddings": len(content_embeddings),
                "final_results": len(results),
                "avg_similarity": round(
                    sum(sim for _, _, sim in top_results) / len(top_results), 3
                )
                if top_results
                else 0,
                "structured_filters_applied": intent.structured_filters,
            },
        }

        # Add query expansion info if expansion occurred
        if self.ENABLE_QUERY_EXPANSION and semantic_query != original_semantic_query:
            response["query_expansion"] = {
                "original_query": original_semantic_query,
                "expanded_query": semantic_query,
                "expansion_applied": True,
            }

        return response

    def _get_embeddings_for_content(
        self, intent: StructuredIntent, content_types: set[str]
    ):
        posts = []
        reels = []

        if "post" in content_types:
            posts = self._build_content_query(
                Post,
                intent,
                require_embeddings=True,
                candidate_limit=self.AI_SEARCH_DEFAULT_CANDIDATE_LIMIT,
            ).all()

        if "reel" in content_types:
            reels = self._build_content_query(
                Reel,
                intent,
                require_embeddings=True,
                candidate_limit=self.AI_SEARCH_DEFAULT_CANDIDATE_LIMIT,
            ).all()

        posts = [
            p
            for p in posts
            if self._fact_check_matches(
                intent, p.fact_checks.order_by(FactCheck.created_at.desc()).first()
            )
        ]
        reels = [
            r
            for r in reels
            if self._fact_check_matches(
                intent, r.fact_checks.order_by(FactCheck.created_at.desc()).first()
            )
        ]

        return posts, reels

    def _prepare_embeddings(self, posts, reels):
        prepared = []

        for post in posts:
            try:
                embedding = (
                    json.loads(post.embedding)
                    if isinstance(post.embedding, str)
                    else post.embedding
                )
                if embedding:
                    prepared.append((post.id, "post", embedding))
            except (json.JSONDecodeError, TypeError) as exc:
                logger.warning(
                    f"[EMBEDDING] Failed to parse embedding for post {post.id}: {exc}"
                )

        for reel in reels:
            try:
                embedding = (
                    json.loads(reel.embedding)
                    if isinstance(reel.embedding, str)
                    else reel.embedding
                )
                if embedding:
                    prepared.append((reel.id, "reel", embedding))
            except (json.JSONDecodeError, TypeError) as exc:
                logger.warning(
                    f"[EMBEDDING] Failed to parse embedding for reel {reel.id}: {exc}"
                )

        return prepared

    def _hydrate_results(self, top_results, intent: StructuredIntent):
        post_ids = [
            content_id
            for content_id, content_type, _ in top_results
            if content_type == "post"
        ]
        reel_ids = [
            content_id
            for content_id, content_type, _ in top_results
            if content_type == "reel"
        ]

        posts_map = {}
        if post_ids:
            posts = Post.query.filter(Post.id.in_(post_ids)).all()
            fact_checks = (
                FactCheck.query.filter(FactCheck.post_id.in_(post_ids))
                .order_by(FactCheck.created_at.asc())
                .all()
            )
            fc_map = {fc.post_id: fc for fc in fact_checks}
            for post in posts:
                posts_map[post.id] = post.to_dict(fact_check=fc_map.get(post.id))

        reels_map = {}
        if reel_ids:
            reels = Reel.query.filter(Reel.id.in_(reel_ids)).all()
            fact_checks = (
                FactCheck.query.filter(FactCheck.reel_id.in_(reel_ids))
                .order_by(FactCheck.created_at.asc())
                .all()
            )
            fc_map = {fc.reel_id: fc for fc in fact_checks}
            for reel in reels:
                reels_map[reel.id] = reel.to_dict(fact_check=fc_map.get(reel.id))

        results = []
        for content_id, content_type, similarity in top_results:
            if content_type == "post" and content_id in posts_map:
                payload = posts_map[content_id]
            elif content_type == "reel" and content_id in reels_map:
                payload = reels_map[content_id]
            else:
                continue

            payload["similarity_score"] = round(similarity, 3)
            payload["content_type"] = content_type
            results.append(payload)

        return results

    def _apply_dynamic_similarity_cutoff(
        self, ranked_results: list[tuple[int, str, float]]
    ):
        if not ranked_results:
            return ranked_results

        best_score = ranked_results[0][2]
        dynamic_cutoff = max(
            self.MIN_DYNAMIC_THRESHOLD, best_score - self.DYNAMIC_THRESHOLD_DELTA
        )

        # STRICT: Only keep results above cutoff, don't fall back to top 1
        trimmed = [item for item in ranked_results if item[2] >= dynamic_cutoff]
        return trimmed

    @staticmethod
    def _simple_stem(word: str) -> str:
        """
        Simple stemming to handle common word variations.
        Examples: disputed→disput, verification→verif, flagged→flag
        """
        # Remove common suffixes
        suffixes = ["ed", "ing", "ly", "ion", "tion", "ation", "ness", "s"]
        word_lower = word.lower()

        for suffix in suffixes:
            if word_lower.endswith(suffix) and len(word_lower) > len(suffix) + 2:
                return word_lower[: -len(suffix)]

        return word_lower

    def _filter_results_by_keywords(
        self,
        results: list[dict],
        tokens: list[str],
        expanded_query: str | None = None,
    ):
        """
        STRICT: Relevance validation that requires semantic AND keyword coverage.

        Strategy:
        1. Very high similarity (≥0.80) - Trust embedding completely (captures synonyms)
        2. High similarity (0.70-0.80) - Require at least one keyword match
        3. Medium similarity (0.60-0.70) - Require majority of keywords (≥60%) to match
        4. Low similarity (<0.60) - Require every keyword (acts as safety net)

        This ensures ONLY genuinely matching content is returned while still
        allowing strong semantic matches when wording differs (e.g., SRK vs Shah Rukh Khan).

        Args:
            results: List of result dictionaries with similarity_score
            tokens: Original semantic tokens from query
            expanded_query: Expanded query string (if query expansion was used)

        Returns:
            Filtered list of results with semantic relevance
        """
        if not results:
            return results

        # If no semantic tokens, this is a structured-only query - return all
        if not tokens:
            return results

        # Extract all possible query terms (original + expanded)
        query_terms = set(tokens)

        if expanded_query:
            expanded_terms = set(re.findall(r"\b[\w-]+\b", expanded_query.lower()))
            query_terms.update(expanded_terms)

        # Remove very short terms and structural keywords
        # BUT keep semantic status keywords like "disputed", "verified", "fake"
        query_terms = {
            term
            for term in query_terms
            if len(term) >= 3 and term not in self.STRUCTURAL_KEYWORDS
        }

        if not query_terms:
            # No valid query terms, trust similarity scores only
            return results

        # Determine how many keywords must be present for medium-confidence matches
        if len(query_terms) <= 2:
            required_matches = 1
        else:
            required_matches = max(
                1, math.ceil(len(query_terms) * self.MIN_KEYWORD_MATCH_RATIO)
            )
        require_all = len(query_terms)

        def _match_stats(text: str) -> tuple[int, bool]:
            exact_matches = {term for term in query_terms if term in text}
            haystack_words = re.findall(r"\b[\w-]+\b", text)
            haystack_stemmed = {self._simple_stem(word) for word in haystack_words}
            fuzzy_matches = {
                term
                for term in query_terms
                if self._simple_stem(term) in haystack_stemmed
            }
            total_matches = len(exact_matches | fuzzy_matches)
            has_exact = bool(exact_matches)
            return total_matches, has_exact

        filtered = []
        for result in results:
            similarity_score = result.get("similarity_score", 0)

            # === TIER 1: Very high similarity (≥0.80) - Trust completely ===
            if similarity_score >= 0.80:
                filtered.append(result)
                continue

            haystack_text = self._build_result_text(result)
            match_count, has_exact = _match_stats(haystack_text)

            # === TIER 2: High similarity (0.70-0.80) - Needs at least one keyword ===
            if similarity_score >= 0.70:
                if match_count >= 1:
                    filtered.append(result)
                continue

            # === TIER 3: Medium similarity (0.60-0.70) - Needs majority of keywords ===
            if similarity_score >= 0.60:
                if match_count >= required_matches:
                    filtered.append(result)
                continue

            # === TIER 4: Low similarity (<0.60) - Require every keyword ===
            if match_count >= require_all and (require_all == 0 or has_exact):
                filtered.append(result)

        # STRICT: If nothing matches, return empty - don't fall back to unrelated results
        return filtered

    @staticmethod
    def _build_result_text(result: dict) -> str:
        parts = []
        caption = result.get("caption") or ""
        if caption:
            parts.append(caption.lower())

        parts.append(str(result.get("verification_status", "")).lower())
        parts.append(str(result.get("processing_status", "")).lower())

        fact_check = result.get("fact_check") or {}
        if isinstance(fact_check, dict):
            for key in ["status", "extracted_text"]:
                value = fact_check.get(key)
                if value:
                    parts.append(str(value).lower())

        return " ".join(parts)

    # --------------------------------------------------------------------- #
    # Query builder helpers
    # --------------------------------------------------------------------- #

    def _build_content_query(
        self,
        model,
        intent: StructuredIntent,
        require_embeddings: bool,
        candidate_limit: int | None,
    ):
        query = model.query.filter(model.user_id == self.user.id)

        if require_embeddings and hasattr(model, "embedding"):
            query = query.filter(model.embedding.isnot(None))

        if intent.verification_status:
            query = query.filter(
                model.verification_status == intent.verification_status
            )

        if intent.processing_status and hasattr(model, "processing_status"):
            query = query.filter(model.processing_status == intent.processing_status)

        if intent.is_edited is not None and hasattr(model, "is_edited"):
            query = query.filter(model.is_edited.is_(intent.is_edited))

        if intent.date_from:
            query = query.filter(model.created_at >= intent.date_from)

        if intent.date_to:
            query = query.filter(model.created_at <= intent.date_to)

        if intent.min_likes is not None and hasattr(model, "likes_count"):
            query = query.filter(model.likes_count >= intent.min_likes)

        if intent.max_likes is not None and hasattr(model, "likes_count"):
            query = query.filter(model.likes_count <= intent.max_likes)

        if intent.min_comments is not None and hasattr(model, "comments_count"):
            query = query.filter(model.comments_count >= intent.min_comments)

        if intent.max_comments is not None and hasattr(model, "comments_count"):
            query = query.filter(model.comments_count <= intent.max_comments)

        if intent.order == "asc":
            query = query.order_by(model.created_at.asc())
        else:
            query = query.order_by(model.created_at.desc())

        limit_value = candidate_limit or intent.limit
        if not limit_value:
            limit_value = candidate_limit or (
                self.AI_SEARCH_DEFAULT_CANDIDATE_LIMIT
                if require_embeddings
                else self.STRUCTURED_ONLY_DEFAULT_LIMIT
            )

        return query.limit(limit_value)

    @staticmethod
    def _fact_check_matches(
        intent: StructuredIntent, fact_check: FactCheck | None
    ) -> bool:
        if not intent.fact_check_status:
            return True
        if not fact_check:
            return False
        return (fact_check.status or "").lower() == intent.fact_check_status.lower()

    def _load_embedding_service(self) -> EmbeddingService:
        try:
            return EmbeddingService(api_key=self.gemini_api_key)
        except Exception as exc:
            logger.error(
                f"[AI_SEARCH] Failed to initialize EmbeddingService: {exc}",
                exc_info=True,
            )
            raise

    def _expand_query_with_gemini(self, query: str) -> str:
        """
        Expand query with synonyms ONLY for very short/ambiguous queries.

        OPTIMIZED: Query expansion is now conservative - only applies to very short
        queries (1-2 words) where context is lacking. Longer queries usually have
        enough context that expansion just adds noise.

        Args:
            query: Original semantic query

        Returns:
            Expanded query (or original if expansion not needed/failed)
        """
        if not self.ENABLE_QUERY_EXPANSION:
            return query

        if not query or len(query.strip()) < 2:
            return query

        # Count meaningful words (not short connectors)
        words = [w for w in query.split() if len(w) > 2]

        # Only expand if query is very short (1-2 meaningful words)
        if len(words) > 2:
            logger.debug(
                f"[AI_SEARCH] Query '{query}' has enough context, skipping expansion"
            )
            return query

        # Check cache first
        cache_key = f"query_expansion:{hashlib.sha256(query.encode()).hexdigest()[:16]}"
        if self.cache:
            cached_expansion = self.cache.get(cache_key)
            if cached_expansion:
                logger.info("[AI_SEARCH] Using cached query expansion")
                return cached_expansion

        try:
            logger.info(f"[AI_SEARCH] Expanding query with Gemini: '{query}'")

            # Use centralized prompt - single source of truth
            if not get_prompt:
                raise RuntimeError(
                    "Prompts package not available - cannot expand query"
                )

            prompt = get_prompt("query_expansion", query=query)

            # Use Gemini API directly (GeminiService doesn't have generate_text method)
            from google import genai

            client = genai.Client(api_key=self.gemini_api_key)

            # Get system instruction if available
            try:
                from app.prompts import get_system_instruction
                system_instruction = get_system_instruction("query_expansion")
            except (ImportError, KeyError):
                system_instruction = None

            # Use a lightweight model for query expansion with system instruction
            response = client.models.generate_content(
                model="gemini-2.5-flash-lite",
                contents=prompt,
                config=genai.types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    max_output_tokens=100,
                    temperature=0.3,
                ),
            )

            # Extract text from response
            if response and hasattr(response, "text") and response.text:
                expanded = response.text.strip()

                # Validate expansion (should contain original query or be similar)
                if query.lower() in expanded.lower() or len(expanded) > len(query):
                    logger.info(f"[AI_SEARCH] Query expanded: '{query}' → '{expanded}'")

                    # Cache the expansion
                    if self.cache:
                        self.cache.set(
                            cache_key, expanded, timeout=self.QUERY_EXPANSION_CACHE_TTL
                        )

                    return expanded
                else:
                    logger.warning(
                        "[AI_SEARCH] Expansion validation failed, using original query"
                    )
                    return query
            else:
                logger.warning(
                    "[AI_SEARCH] Empty response from Gemini, using original query"
                )
                return query

        except Exception as exc:
            logger.error(
                f"[AI_SEARCH] Query expansion failed: {exc}, using original query",
                exc_info=True,
            )
            # Fallback to original query on error
            return query

    # --------------------------------------------------------------------- #
    # Utility
    # --------------------------------------------------------------------- #

    @staticmethod
    def build_cache_key(username: str, query: str) -> str:
        query_hash = hashlib.sha256(query.lower().strip().encode()).hexdigest()[:16]
        return f"ai_search:{username}:{query_hash}"
