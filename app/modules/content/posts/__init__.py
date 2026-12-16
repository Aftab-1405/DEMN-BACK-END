"""Attach endpoint handlers to the posts blueprint on first import."""

from . import comments, delete, likes, progress, publish, read  # noqa: F401
from .blueprint import posts_bp

__all__ = ["posts_bp"]
