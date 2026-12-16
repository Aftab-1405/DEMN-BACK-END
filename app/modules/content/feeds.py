"""Public post and reel feed assembly."""

from . import repository
from .models import Post, Reel


def public_feed(model, user_id, page, per_page):
    key = {Post: "posts", Reel: "reels"}[model]
    result = repository.public_page(model, page, per_page)
    liked, checks = repository.engagement(model, result.items, user_id)
    return {
        key: [
            item.to_dict(
                current_user_id=user_id,
                is_liked=item.id in liked,
                fact_check=checks.get(item.id),
            )
            for item in result.items
        ],
        "total": result.total,
        "pages": result.pages,
        "current_page": page,
    }
