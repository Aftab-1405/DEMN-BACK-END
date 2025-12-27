"""
Prompt management module for Gemini API prompts.
All prompts are centralized here for easy maintenance and updates.
"""

from app.prompts.gemini_prompts import (
    PROMPT_KEYS,
    get_prompt,
    get_system_instruction,
)

__all__ = ["get_prompt", "get_system_instruction", "PROMPT_KEYS"]
