import logging

from flask import jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy.orm import joinedload

from app.extensions import get_rate_limit, limiter
from app.middleware.security import sanitize_request_data
from app.models import FactCheck, Reel

from ..policy import (
    MAX_COMMENT_LENGTH,
)
from .blueprint import reels_bp

logger = logging.getLogger(__name__)


@reels_bp.route("/<int:reel_id>/chat", methods=["POST"])
@limiter.limit(get_rate_limit("RATELIMIT_COMMENT_CREATION"))  # Reuse comment rate limit
@jwt_required()
def reel_chat(reel_id):
    """
    Chat with AI about a specific reel.

    Request body:
    {
        "message": "User's question about the reel",
        "history": [
            {"role": "user", "content": "Previous question"},
            {"role": "assistant", "content": "Previous answer"}
        ]
    }
    """
    from app.modules.content.chat import get_reel_chat_service

    # Get reel with fact check data
    reel = Reel.query.options(joinedload(Reel.author)).filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    # Get request data
    data = sanitize_request_data(request.get_json() or {})
    message = data.get("message", "").strip()
    history = data.get("history", [])

    if not message:
        return jsonify({"error": "Message is required"}), 400

    # Validate message length (reuse comment length limit)
    if len(message) > MAX_COMMENT_LENGTH:
        return jsonify(
            {
                "error": f"Message too long. Maximum {MAX_COMMENT_LENGTH} characters allowed",
                "max_length": MAX_COMMENT_LENGTH,
            }
        ), 400

    # Validate history format
    if not isinstance(history, list):
        return jsonify({"error": "History must be an array"}), 400

    # Limit history to prevent context overflow
    history = history[-10:]  # Keep only last 10 exchanges

    try:
        # Get fact check for context
        fact_check = FactCheck.query.filter_by(reel_id=reel_id).first()

        # Build reel data for chat service
        reel_data = {
            "id": reel.id,
            "caption": reel.caption or "",
            "verification_status": reel.verification_status,
            "processing_status": reel.processing_status,
            "extracted_text": fact_check.extracted_text if fact_check else "",
            "author": {
                "username": reel.author.username if reel.author else "Unknown",
            },
            "fact_check": fact_check.to_dict() if fact_check else None,
        }

        # Get chat service and generate response
        chat_service = get_reel_chat_service()
        response = chat_service.chat(
            reel_data=reel_data,
            user_message=message,
            conversation_history=history,
        )

        if response.get("success"):
            return jsonify(
                {
                    "success": True,
                    "response": response.get("response", ""),
                    "reel_id": reel_id,
                }
            ), 200
        else:
            logger.error(
                f"Chat service error for reel {reel_id}: {response.get('error')}"
            )
            return jsonify(
                {
                    "error": "Failed to generate response",
                    "message": response.get(
                        "error", "AI service temporarily unavailable"
                    ),
                }
            ), 500

    except Exception as e:
        logger.error(f"Chat endpoint error for reel {reel_id}: {str(e)}", exc_info=True)
        return jsonify(
            {
                "error": "Chat service error",
                "message": "Unable to process your message. Please try again.",
            }
        ), 500


@reels_bp.route("/<int:reel_id>/chat/insights", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_REEL_LOOKUP"))  # Reuse lookup rate limit
@jwt_required()
def reel_chat_insights(reel_id):
    """
    Get quick AI insights and suggested questions for a reel.
    Called when user opens the chat panel.
    """
    from app.modules.content.chat import get_reel_chat_service

    # Get reel with fact check data
    reel = Reel.query.options(joinedload(Reel.author)).filter_by(id=reel_id).first()

    if not reel:
        return jsonify({"error": "Reel not found"}), 404

    try:
        # Get fact check for context
        fact_check = FactCheck.query.filter_by(reel_id=reel_id).first()

        # Build reel data for chat service
        reel_data = {
            "id": reel.id,
            "caption": reel.caption or "",
            "verification_status": reel.verification_status,
            "processing_status": reel.processing_status,
            "extracted_text": fact_check.extracted_text if fact_check else "",
            "author": {
                "username": reel.author.username if reel.author else "Unknown",
            },
            "fact_check": fact_check.to_dict() if fact_check else None,
        }

        # Get chat service and generate insights
        chat_service = get_reel_chat_service()
        insights = chat_service.get_quick_insights(reel_data)

        if insights.get("success"):
            return jsonify(
                {
                    "success": True,
                    "summary": insights.get("summary", ""),
                    "suggested_questions": insights.get("suggested_questions", []),
                    "reel_id": reel_id,
                }
            ), 200
        else:
            # Return default insights on error
            logger.warning(
                f"Insights generation failed for reel {reel_id}: {insights.get('error')}"
            )
            return jsonify(
                {
                    "success": True,
                    "summary": "Ask me anything about this reel!",
                    "suggested_questions": [
                        "What is this reel about?",
                        "Has this content been fact-checked?",
                        "Are there any disputed claims?",
                    ],
                    "reel_id": reel_id,
                    "fallback": True,
                }
            ), 200

    except Exception as e:
        logger.error(
            f"Insights endpoint error for reel {reel_id}: {str(e)}", exc_info=True
        )
        # Return default insights on error
        return jsonify(
            {
                "success": True,
                "summary": "Ask me anything about this reel!",
                "suggested_questions": [
                    "What is this reel about?",
                    "Has this content been fact-checked?",
                    "Are there any disputed claims?",
                ],
                "reel_id": reel_id,
                "fallback": True,
            }
        ), 200
