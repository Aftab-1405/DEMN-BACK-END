"""Assemble mixed feeds in the order returned by the repository."""

from . import repository


def following_feed(user_id, page, per_page):
    rows, combined = repository.following_page(user_id, page, per_page)
    items = _serialize(rows, user_id, include_likes=True)
    return items, repository.count_items(combined)


def explore_feed(user_id, page, per_page):
    rows, combined = repository.explore_page(page, per_page)
    items = _serialize(rows, user_id, include_likes=bool(user_id))
    return items, repository.count_items(combined)


def _serialize(rows, user_id, *, include_likes):
    posts, reels, checks, liked = repository.load_items(
        rows, user_id, include_likes=include_likes
    )
    by_type = {"post": posts, "reel": reels}
    items = []
    for row in rows:
        kind = row.content_type
        item = by_type[kind].get(row.id)
        if item is None:
            continue
        data = item.to_dict(
            current_user_id=user_id,
            is_liked=row.id in liked[kind],
            fact_check=checks.get((kind, row.id)),
        )
        data["type"] = kind
        items.append(data)
    return items
