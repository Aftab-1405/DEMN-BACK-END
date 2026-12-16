"""Reel AI Chat Service.

Provides contextual AI chat functionality for reels.
Uses Gemini to answer user questions about reel content with full context
including captions, extracted text, fact-check data, and claims.
Includes Google Search grounding for out-of-context queries.
"""

import json
import logging
from typing import Any

from app.services.gemini.base import GeminiBaseService
from google.genai import types

logger = logging.getLogger(__name__)


class ReelChatService(GeminiBaseService):
    """AI Chat service for contextual reel conversations."""

    TASK_TYPE = "reel_chat"

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key)
        logger.info("[REEL CHAT] Service initialized")

    def build_reel_context(self, reel_data: dict[str, Any]) -> str:
        """Build comprehensive context string from reel data."""
        context_parts = []

        # Basic reel info
        context_parts.append("=== REEL INFORMATION ===")
        if reel_data.get("caption"):
            context_parts.append(f"Caption: {reel_data['caption']}")
        if reel_data.get("author"):
            author = reel_data["author"]
            context_parts.append(f"Creator: @{author.get('username', 'unknown')}")

        # Extracted content (speech/text from video)
        if reel_data.get("extracted_text"):
            context_parts.append("\n=== EXTRACTED CONTENT FROM VIDEO ===")
            context_parts.append(reel_data["extracted_text"])

        # Fact-check data
        fact_check = reel_data.get("fact_check")
        if fact_check:
            context_parts.append("\n=== FACT-CHECK ANALYSIS ===")
            context_parts.append(
                f"Verification Status: {reel_data.get('verification_status', 'unknown')}"
            )

            # Claims
            claims = (
                fact_check.get("claims") or fact_check.get("extracted_claims") or []
            )
            if claims:
                context_parts.append(f"\nClaims Identified ({len(claims)}):")
                for i, claim in enumerate(claims, 1):
                    if isinstance(claim, dict):
                        claim_text = claim.get("claim") or claim.get("text", str(claim))
                        verdict = claim.get("verdict", "")
                        context_parts.append(f"  {i}. {claim_text}")
                        if verdict:
                            context_parts.append(f"     Verdict: {verdict}")
                    else:
                        context_parts.append(f"  {i}. {claim}")

            # AI analysis/summary
            if fact_check.get("ai_analysis"):
                context_parts.append(f"\nAI Analysis: {fact_check['ai_analysis']}")
            if fact_check.get("summary"):
                context_parts.append(f"\nSummary: {fact_check['summary']}")

            # Sources
            sources = fact_check.get("sources") or []
            if sources:
                context_parts.append(f"\nSources Used ({len(sources)}):")
                for source in sources[:5]:  # Limit to 5 sources
                    if isinstance(source, dict):
                        name = source.get("name") or source.get("title", "Unknown")
                        url = source.get("url", "")
                        context_parts.append(f"  - {name}: {url}")
                    else:
                        context_parts.append(f"  - {source}")

            # Confidence score
            if fact_check.get("confidence_score"):
                context_parts.append(
                    f"\nConfidence Score: {fact_check['confidence_score']}%"
                )

        return "\n".join(context_parts)

    def chat(
        self,
        reel_data: dict[str, Any],
        user_message: str,
        conversation_history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """
        Process a chat message about a reel with full context.
        Uses Google Search grounding to answer questions beyond reel context.

        Args:
            reel_data: Complete reel data including fact-check info
            user_message: User's question or message
            conversation_history: Previous messages in the conversation

        Returns:
            Dict with AI response and metadata
        """
        if not user_message or not user_message.strip():
            return {
                "success": False,
                "error": "Message cannot be empty",
                "response": None,
            }

        try:
            # Build context from reel data
            reel_context = self.build_reel_context(reel_data)

            # Build conversation history string
            history_str = ""
            if conversation_history:
                history_parts = []
                for msg in conversation_history[-10:]:  # Last 10 messages
                    role = msg.get("role", "user")
                    content = msg.get("content", "")
                    history_parts.append(f"{role.upper()}: {content}")
                history_str = "\n".join(history_parts)

            # Get system instruction
            try:
                system_instruction = self._resolve_system_instruction("reel_chat")
                prompt = self._resolve_prompt(
                    "reel_chat",
                    reel_context=reel_context,
                    chat_history=history_str,
                    user_message=user_message,
                )
            except RuntimeError:
                # Fallback if not in prompts package
                system_instruction = None
                prompt = self._build_fallback_prompt(
                    reel_context, history_str, user_message
                )

            # Configure Google Search grounding tool with system instruction
            grounding_tool = types.Tool(google_search=types.GoogleSearch())
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=[grounding_tool],
                temperature=0.7,  # Slightly higher for conversational responses
            )

            # Execute with model failover
            def execute(model_name: str) -> dict[str, Any]:
                self._apply_rate_limit(estimated_tokens=2000, model_name=model_name)

                response = self._retry_with_backoff(
                    self.client.models.generate_content,
                    model=model_name,
                    contents=prompt,
                    config=config,
                    estimated_tokens=2000,
                    model_name=model_name,
                )

                response_text = response.text.strip() if response.text else ""

                # Check if grounding was used
                grounding_used = self._check_grounding_used(response)

                return {
                    "model_used": model_name,
                    "response": response_text,
                    "grounding_used": grounding_used,
                }

            result = self._execute_with_model_failover(self.TASK_TYPE, execute)

            logger.info(
                f"[REEL CHAT] Response generated using {result.get('model_used')} "
                f"(grounding: {'✅' if result.get('grounding_used') else '❌'})"
            )

            return {
                "success": True,
                "response": result["response"],
                "model_used": result["model_used"],
                "grounding_used": result.get("grounding_used", False),
            }

        except Exception as e:
            logger.error(f"[REEL CHAT] Error: {str(e)}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "response": "I'm sorry, I encountered an error processing your question. Please try again.",
            }

    def _check_grounding_used(self, response) -> bool:
        """Check if Google Search grounding was actually used in the response."""
        try:
            if not response.candidates:
                return False
            candidate = response.candidates[0]
            if (
                not hasattr(candidate, "grounding_metadata")
                or not candidate.grounding_metadata
            ):
                return False
            metadata = candidate.grounding_metadata
            # Check for grounding chunks or search queries
            has_chunks = (
                hasattr(metadata, "grounding_chunks") and metadata.grounding_chunks
            )
            has_queries = (
                hasattr(metadata, "web_search_queries") and metadata.web_search_queries
            )
            return bool(has_chunks or has_queries)
        except Exception:
            return False

    def _build_fallback_prompt(
        self, reel_context: str, history_str: str, user_message: str
    ) -> str:
        """Build fallback prompt if centralized prompt is unavailable."""
        prompt = f"""You are D.E.M.N, an AI assistant helping users understand content from a social media reel.
You have access to the reel's content, fact-check analysis, and verification data.
You also have Google Search capability to answer questions beyond the reel's context.

Your role:
- Answer questions about the reel's content accurately using the provided context
- Explain fact-check findings in simple terms
- Help users understand claims and their verification status
- For questions OUTSIDE the reel's context, use Google Search to find accurate information
- Be conversational, helpful, and concise
- If you use web search, provide accurate information from reliable sources
- Always be honest about what you know vs what you found via search

REEL CONTEXT:
{reel_context}

"""
        if history_str:
            prompt += f"""CONVERSATION HISTORY:
{history_str}

"""
        prompt += f"""USER MESSAGE: {user_message}

Instructions:
1. If the question is about the reel content, answer using the context above
2. If the question is outside the reel's scope, use Google Search to find the answer
3. Keep responses concise but informative
4. Be conversational and helpful"""

        return prompt

    def get_quick_insights(self, reel_data: dict[str, Any]) -> dict[str, Any]:
        """
        Generate quick AI insights and suggested questions for a reel.
        Uses Gemini to create contextual summary and questions.
        """
        try:
            # Build context
            reel_context = self.build_reel_context(reel_data)

            # Try to get system instruction and prompt from centralized prompts
            try:
                system_instruction = self._resolve_system_instruction("reel_chat_insights")
                prompt = self._resolve_prompt(
                    "reel_chat_insights",
                    reel_context=reel_context,
                )
            except RuntimeError:
                # Fallback prompt
                system_instruction = None
                prompt = f"""Generate a brief summary and 3-4 suggested questions for a social media reel.

REEL CONTEXT:
{reel_context}

Provide output as JSON:
{{
    "summary": "1-2 sentence summary of the reel content",
    "suggested_questions": [
        "Question 1",
        "Question 2",
        "Question 3"
    ]
}}

Make questions specific to this reel's content, claims, and verification status.
Output ONLY valid JSON, no other text."""

            # Build config with system instruction
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
            ) if system_instruction else None

            # Execute with model failover
            def execute(model_name: str) -> dict[str, Any]:
                self._apply_rate_limit(estimated_tokens=1000, model_name=model_name)

                kwargs = {
                    "model": model_name,
                    "contents": prompt,
                    "estimated_tokens": 1000,
                    "model_name": model_name,
                }
                if config:
                    kwargs["config"] = config

                response = self._retry_with_backoff(
                    self.client.models.generate_content,
                    **kwargs,
                )

                response_text = response.text.strip() if response.text else ""

                # Parse JSON response
                try:
                    # Clean response - remove markdown code blocks if present
                    if response_text.startswith("```"):
                        response_text = response_text.split("```")[1]
                        if response_text.startswith("json"):
                            response_text = response_text[4:]

                    parsed = json.loads(response_text)
                    return {
                        "success": True,
                        "summary": parsed.get("summary", ""),
                        "suggested_questions": parsed.get("suggested_questions", []),
                    }
                except json.JSONDecodeError:
                    # Return default if parsing fails
                    return {
                        "success": True,
                        "summary": "Ask me anything about this reel!",
                        "suggested_questions": [
                            "What is this reel about?",
                            "Has this content been verified?",
                            "Are there any disputed claims?",
                        ],
                        "fallback": True,
                    }

            result = self._execute_with_model_failover(self.TASK_TYPE, execute)
            return result

        except Exception as e:
            logger.error(f"[REEL CHAT] Insights error: {str(e)}", exc_info=True)
            # Return default insights on error
            return {
                "success": True,
                "summary": "Ask me anything about this reel!",
                "suggested_questions": [
                    "What is this reel about?",
                    "Has this content been fact-checked?",
                    "Are there any disputed claims?",
                ],
                "fallback": True,
            }


# Singleton instance
_reel_chat_service: ReelChatService | None = None


def get_reel_chat_service() -> ReelChatService | None:
    """Get or create the reel chat service singleton."""
    global _reel_chat_service

    if _reel_chat_service is None:
        import os

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            logger.error("[REEL CHAT] GEMINI_API_KEY not configured")
            return None
        _reel_chat_service = ReelChatService(api_key)

    return _reel_chat_service


__all__ = ["ReelChatService", "get_reel_chat_service"]
