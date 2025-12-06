"""Backward-compatible entry point for the modular Gemini service package."""

from app.services.gemini import GeminiService

__all__ = ["GeminiService"]
