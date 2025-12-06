"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. AUTH FLOW: Helper → get_optional_user_id() - Optional JWT validation for public endpoints
═══════════════════════════════════════════════════════════
"""

import logging

logger = logging.getLogger(__name__)


def get_optional_user_id():
    # ─── AUTH FLOW: Optional JWT Validation ─── Verify JWT without raising exceptions (for public endpoints)
    try:
        from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

        verify_jwt_in_request(optional=True)
        identity = get_jwt_identity()
        return int(identity) if identity else None
    except Exception as e:
        logger.debug(f"JWT verification failed (optional): {e}")
        return None
