"""Read mixed-feed order, content and viewer-specific engagement."""

from sqlalchemy import literal_column, union_all
from sqlalchemy.orm import joinedload

from app.models import FactCheck, Like, Post, Reel, db, followers


def following_page(user_id, page, per_page):
    # Get IDs of followed users (optimized query)
    followed_ids = (
        db.session.query(followers.c.followed_id)
        .filter(followers.c.follower_id == user_id)
        .all()
    )
    followed_ids = [fid[0] for fid in followed_ids]
    followed_ids.append(user_id)  # Include own posts

    # Subquery for posts with type marker
    posts_query = db.session.query(
        Post.id.label("id"),
        Post.created_at.label("created_at"),
        literal_column("'post'").label("content_type"),
    ).filter(Post.user_id.in_(followed_ids), Post.verification_status != "pending")

    # Subquery for reels with type marker
    reels_query = db.session.query(
        Reel.id.label("id"),
        Reel.created_at.label("created_at"),
        literal_column("'reel'").label("content_type"),
    ).filter(Reel.user_id.in_(followed_ids), Reel.verification_status != "pending")

    # Combine and paginate at DB level
    combined = union_all(posts_query, reels_query).alias("combined_feed")

    paginated = (
        db.session.query(combined.c.id, combined.c.created_at, combined.c.content_type)
        .order_by(combined.c.created_at.desc())
        .limit(per_page)
        .offset((page - 1) * per_page)
        .all()
    )
    return paginated, combined


def explore_page(page, per_page):
    # Use union query with DB-level pagination
    posts_query = db.session.query(
        Post.id.label("id"),
        Post.created_at.label("created_at"),
        Post.likes_count.label("likes_count"),
        Post.comments_count.label("comments_count"),
        literal_column("'post'").label("content_type"),
    ).filter(Post.verification_status != "pending")

    reels_query = db.session.query(
        Reel.id.label("id"),
        Reel.created_at.label("created_at"),
        Reel.likes_count.label("likes_count"),
        Reel.comments_count.label("comments_count"),
        literal_column("'reel'").label("content_type"),
    ).filter(Reel.verification_status != "pending")

    # Combine and sort by engagement
    combined = union_all(posts_query, reels_query).alias("combined_explore")

    paginated = (
        db.session.query(
            combined.c.id,
            combined.c.created_at,
            combined.c.likes_count,
            combined.c.comments_count,
            combined.c.content_type,
        )
        .order_by(
            (combined.c.likes_count + combined.c.comments_count).desc(),
            combined.c.created_at.desc(),
        )
        .limit(per_page)
        .offset((page - 1) * per_page)
        .all()
    )
    return paginated, combined


def count_items(combined):
    return db.session.query(combined).count()


def load_items(paginated, user_id, *, include_likes):
    # Batch fetch actual objects
    post_ids = [item.id for item in paginated if item.content_type == "post"]
    reel_ids = [item.id for item in paginated if item.content_type == "reel"]

    posts_map = (
        {
            p.id: p
            for p in Post.query.options(joinedload(Post.author))
            .filter(Post.id.in_(post_ids))
            .all()
        }
        if post_ids
        else {}
    )
    reels_map = (
        {
            r.id: r
            for r in Reel.query.options(joinedload(Reel.author))
            .filter(Reel.id.in_(reel_ids))
            .all()
        }
        if reel_ids
        else {}
    )

    # --- OPTIMIZATION: Batch Fetch FactChecks and Likes ---
    fact_checks_map = {}
    liked_content = {"post": set(), "reel": set()}

    # Fetch all related data for posts
    if post_ids:
        fcs = (
            FactCheck.query.filter(FactCheck.post_id.in_(post_ids))
            .order_by(FactCheck.created_at.asc())
            .all()
        )
        for fc in fcs:
            fact_checks_map[("post", fc.post_id)] = fc

        if include_likes:
            likes = Like.query.filter(
                Like.user_id == user_id, Like.post_id.in_(post_ids)
            ).all()
            liked_content["post"] = {like.post_id for like in likes}

    # Fetch all related data for reels
    if reel_ids:
        fcs = (
            FactCheck.query.filter(FactCheck.reel_id.in_(reel_ids))
            .order_by(FactCheck.created_at.asc())
            .all()
        )
        for fc in fcs:
            fact_checks_map[("reel", fc.reel_id)] = fc

        if include_likes:
            likes = Like.query.filter(
                Like.user_id == user_id, Like.reel_id.in_(reel_ids)
            ).all()
            liked_content["reel"] = {like.reel_id for like in likes}
    return posts_map, reels_map, fact_checks_map, liked_content
