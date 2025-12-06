"""
Prompt management module for Gemini API prompts.
All prompts are centralized here for easy maintenance and updates.
"""

from app.prompts.gemini_prompts import (
    PROMPT_KEYS,
    get_prompt,
)

__all__ = ["get_prompt", "PROMPT_KEYS"]
