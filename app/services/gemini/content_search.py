import json
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from .base import GeminiBaseService
from .dependencies import APIRateLimiter

logger = logging.getLogger(__name__)


class ContentSearch:
    """Semantic search across stored posts and reels."""

    def __init__(self, service: GeminiBaseService) -> None:
        self.service = service

    def search_content(
        self, query: str, content_list: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        try:
            logger.info(f"[GEMINI] Searching content with query: {query}")

            content_summary: list[dict[str, Any]] = []
            for idx, content in enumerate(content_list):
                caption = content.get("caption") or ""
                extracted = content.get("extracted_text") or ""
                verification_status = content.get("verification_status")
                is_edited = content.get("is_edited")
                likes_count = content.get("likes_count")
                comments_count = content.get("comments_count")
                flags = content.get("flags")

                item = content.get("item")
                if item is not None:
                    try:
                        if verification_status is None:
                            verification_status = getattr(
                                item, "verification_status", None
                            )
                        if is_edited is None:
                            is_edited = getattr(item, "is_edited", None)
                        if likes_count is None and hasattr(item, "get_like_count"):
                            likes_count = item.get_like_count()  # type: ignore[arg-type]
                        if comments_count is None and hasattr(
                            item, "get_comment_count"
                        ):
                            comments_count = item.get_comment_count()  # type: ignore[arg-type]
                    except Exception as exc:  # pragma: no cover - defensive logging
                        logger.error(f"Data processing error: {exc}")

                content_text = f"{caption} {extracted}".strip()
                summary_text = content_text[:800]

                content_summary.append(
                    {
                        "index": idx,
                        "id": content["id"],
                        "type": content["type"],
                        "caption": caption[:300],
                        "extracted_text": (extracted[:500] if extracted else ""),
                        "text": summary_text,
                        "date": content.get("created_at", ""),
                        "verification_status": verification_status,
                        "is_edited": bool(is_edited) if is_edited is not None else None,
                        "likes_count": likes_count,
                        "comments_count": comments_count,
                        "flags": flags
                        or (verification_status and [verification_status])
                        or [],
                    }
                )

            if not content_summary:
                return {"success": True, "matching_ids": []}

            q_lower = query.lower()
            content_type_filter: str | None = None
            if any(word in q_lower for word in ["reels", "reel", "video", "videos"]):
                content_type_filter = "reel"
            elif any(
                word in q_lower
                for word in [
                    "posts",
                    "post",
                    "photo",
                    "photos",
                    "picture",
                    "pictures",
                    "image",
                    "images",
                ]
            ):
                content_type_filter = "post"

            if content_type_filter:
                content_summary = [
                    c for c in content_summary if c["type"] == content_type_filter
                ]
                if not content_summary:
                    return {
                        "success": True,
                        "matching_ids": [],
                        "explanation": f"No {content_type_filter}s found",
                    }

            # Get system instruction and user content for narration
            narration_system_instruction = self.service._resolve_system_instruction("search_narration")
            narration_user_content = self.service._resolve_prompt(
                "search_narration",
                query=query,
                content_type_filter=content_type_filter or "any",
                total_items=len(content_summary),
            )

            narration_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=narration_user_content, image_count=0, expected_output=200
                )
                if APIRateLimiter
                else 500
            )

            def run_narration(active_model: str):
                from google.genai import types

                logger.info(f"[GEMINI] Search narration using model '{active_model}'")
                
                config = types.GenerateContentConfig(
                    system_instruction=narration_system_instruction,
                )
                
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=narration_user_content,
                    config=config,
                    estimated_tokens=narration_tokens,
                    model_name=active_model,
                )

            narration_response = self.service._execute_with_model_failover(
                "search", run_narration
            )
            search_narration = narration_response.text.strip()

            content_type_filter_line = (
                f"Content Type Filter: {content_type_filter}"
                if content_type_filter
                else "Content Type Filter: none"
            )

            # Get system instruction and user content for semantic search
            search_system_instruction = self.service._resolve_system_instruction("semantic_search")
            search_user_content = self.service._resolve_prompt(
                "semantic_search",
                query=query,
                content_type_filter_line=content_type_filter_line,
                content_summary=json.dumps(content_summary, indent=2),
            )

            estimated_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=search_user_content, image_count=0, expected_output=500
                )
                if APIRateLimiter
                else 1200
            )

            def run_search(active_model: str):
                from google.genai import types

                logger.info(f"[GEMINI] Semantic search using model '{active_model}'")
                
                config = types.GenerateContentConfig(
                    system_instruction=search_system_instruction,
                )
                
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=search_user_content,
                    config=config,
                    estimated_tokens=estimated_tokens,
                    model_name=active_model,
                )

            response = self.service._execute_with_model_failover("search", run_search)
            result_text = response.text.strip()
            result = self.service._extract_json(result_text)

            if result:
                matching_ids: list[tuple[Any, Any]] = []

                if "matching_indices" in result:
                    for idx in result["matching_indices"]:
                        if isinstance(idx, int) and 0 <= idx < len(content_summary):
                            item = content_summary[idx]
                            matching_ids.append((item["id"], item["type"]))
                elif "matching_ids" in result:
                    lookup = {c["id"]: c for c in content_summary}
                    for cid in result["matching_ids"]:
                        if cid in lookup:
                            content_item = lookup[cid]
                            matching_ids.append(
                                (content_item["id"], content_item["type"])
                            )

                if matching_ids:
                    logger.info(f"[GEMINI] Found {len(matching_ids)} matching items")
                    return {
                        "success": True,
                        "matching_ids": matching_ids,
                        "narration": search_narration,
                        "result_details": result.get("result_details", {}),
                        "explanation": result.get("explanation", ""),
                    }

            heur_matches: list[tuple[Any, Any]] = []
            now = datetime.now(timezone.utc)
            start_cutoff: datetime | None = None

            if "last week" in q_lower:
                start_cutoff = now - timedelta(days=7)
            elif "last month" in q_lower:
                start_cutoff = now - timedelta(days=30)
            elif "today" in q_lower:
                start_cutoff = datetime(
                    now.year, now.month, now.day, tzinfo=timezone.utc
                )

            for content_item in content_summary:
                if (
                    content_type_filter
                    and content_item.get("type") != content_type_filter
                ):
                    continue

                text_block = (
                    f"{content_item.get('caption', '')} {content_item.get('extracted_text', '') or ''} {content_item.get('text', '')}"
                ).lower()
                matched = False

                if start_cutoff and content_item.get("date"):
                    try:
                        created = datetime.fromisoformat(content_item.get("date"))
                        if created < start_cutoff:
                            continue
                    except Exception as exc:  # pragma: no cover - parsing guard
                        logger.error(f"Data processing error: {exc}")

                for token in q_lower.split():
                    if token and token in text_block:
                        matched = True
                        break

                if not matched and ("disputed" in q_lower or "verified" in q_lower):
                    flags = [flag.lower() for flag in (content_item.get("flags") or [])]
                    if "disputed" in q_lower and "disputed" in flags:
                        matched = True
                    if "verified" in q_lower and "verified" in flags:
                        matched = True

                if matched:
                    heur_matches.append((content_item["id"], content_item["type"]))

            fallback_narration = (
                f"I searched through your {content_type_filter or 'content'}"
            )
            if start_cutoff:
                fallback_narration += f" from {start_cutoff.strftime('%B %d, %Y')}"
            fallback_narration += (
                f" and found {len(heur_matches)} matching items."
                if heur_matches
                else " but didn't find any matches."
            )

            return {
                "success": True,
                "matching_ids": heur_matches,
                "narration": fallback_narration,
                "result_details": {
                    "total_matches": len(heur_matches),
                    "date_range": str(start_cutoff) if start_cutoff else None,
                    "content_types": [content_type_filter]
                    if content_type_filter
                    else ["post", "reel"],
                    "sorting": "relevance",
                },
                "explanation": "heuristic fallback",
            }

        except Exception as exc:  # pragma: no cover - API edge cases
            logger.error(f"[GEMINI ERROR] search_content failed: {exc}", exc_info=True)
            return {"success": False, "error": str(exc)}
