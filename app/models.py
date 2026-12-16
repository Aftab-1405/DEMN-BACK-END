"""Load all SQLAlchemy mappings and preserve the shared model import surface."""

from app.extensions import db
from app.modules.accounts.models import RefreshToken, User, followers
from app.modules.content.models import Comment, Like, Post, Reel
from app.modules.notifications.models import Notification
from app.modules.verification.models import FactCheck

__all__ = [
    "db",
    "User",
    "followers",
    "Post",
    "Reel",
    "Comment",
    "Like",
    "FactCheck",
    "Notification",
    "RefreshToken",
]
