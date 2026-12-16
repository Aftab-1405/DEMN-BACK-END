"""Read public feed pages with the same queries for posts and reels."""

from sqlalchemy.orm import joinedload
from app.models import FactCheck, Like, Post, Reel


def public_page(model, page, per_page):
    return (
        model.query.options(joinedload(model.author))
        .filter(model.verification_status != "pending")
        .order_by(model.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )


def engagement(model, items, user_id):
    if not items:
        return set(), {}
    key = {Post: "post_id", Reel: "reel_id"}[model]
    ids = [item.id for item in items]
    likes = Like.query.filter(
        Like.user_id == user_id, getattr(Like, key).in_(ids)
    ).all()
    checks = (
        FactCheck.query.filter(getattr(FactCheck, key).in_(ids))
        .order_by(FactCheck.created_at.asc())
        .all()
    )
    # Retain the last check in chronological order for each item.
    return {getattr(like, key) for like in likes}, {
        getattr(check, key): check for check in checks
    }
