"""Attach endpoint handlers to the reels blueprint on first import."""

from . import chat, comments, delete, likes, progress, publish, read  # noqa: F401
from .blueprint import reels_bp

__all__ = ["reels_bp"]
