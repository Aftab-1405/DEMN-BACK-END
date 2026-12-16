"""Analytics operations shared by HTTP handlers and offline callers."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import desc, func

from app.models import FactCheck, Post, Reel, User, db


def fact_check_stats(days):
    start_date = datetime.now(timezone.utc) - timedelta(days=days)

    # Get fact check distribution
    fact_checks = FactCheck.query.filter(FactCheck.created_at >= start_date).all()

    status_counts = {
        "verified": 0,
        "disputed": 0,
        "unverified": 0,
        "no_claims": 0,
        "personal": 0,
    }

    total_claims = 0

    for fc in fact_checks:
        status = fc.status or "unverified"
        if status in status_counts:
            status_counts[status] += 1

        # Count claims
        if fc.claims_detected:
            total_claims += len(fc.claims_detected)

    total_fact_checks = len(fact_checks)
    avg_claims_per_check = (
        total_claims / total_fact_checks if total_fact_checks > 0 else 0
    )

    return {
        "total_fact_checks": total_fact_checks,
        "total_claims": total_claims,
        "avg_claims_per_content": round(avg_claims_per_check, 2),
        "status_distribution": status_counts,
        "accuracy_rate": round(status_counts["verified"] / total_fact_checks * 100, 1)
        if total_fact_checks > 0
        else None,
    }


def trending_content(content_type, limit):

    # Last 7 days
    start_date = datetime.now(timezone.utc) - timedelta(days=7)

    trending = []

    if content_type in ["all", "post"]:
        # Get posts with engagement counts using denormalized counters to avoid
        # over-counting from LIKE/COMMENT join multiplicity
        posts = (
            db.session.query(
                Post, (Post.likes_count + Post.comments_count).label("engagement")
            )
            .filter(Post.created_at >= start_date)
            .order_by(desc("engagement"), desc(Post.created_at))
            .limit(limit)
            .all()
        )

        for post, engagement in posts:
            likes = post.likes_count
            comments = post.comments_count
            total_engagement = (
                engagement if engagement is not None else (likes + comments)
            )

            trending.append(
                {
                    "type": "post",
                    "id": post.id,
                    "author": post.author.to_dict(),
                    "caption": post.caption,
                    "image_url": post.image_url,
                    "likes": likes,
                    "comments": comments,
                    "engagement": int(total_engagement),
                    "verification_status": post.verification_status,
                    "created_at": post.created_at.isoformat(),
                }
            )

    if content_type in ["all", "reel"]:
        # Get reels with engagement counts using denormalized counters
        reels = (
            db.session.query(
                Reel, (Reel.likes_count + Reel.comments_count).label("engagement")
            )
            .filter(Reel.created_at >= start_date)
            .order_by(desc("engagement"), desc(Reel.created_at))
            .limit(limit)
            .all()
        )

        for reel, engagement in reels:
            likes = reel.likes_count
            comments = reel.comments_count
            total_engagement = (
                engagement if engagement is not None else (likes + comments)
            )

            trending.append(
                {
                    "type": "reel",
                    "id": reel.id,
                    "author": reel.author.to_dict(),
                    "caption": reel.caption,
                    "video_url": reel.video_url,
                    "thumbnail_url": reel.thumbnail_url,
                    "likes": likes,
                    "comments": comments,
                    "engagement": int(total_engagement),
                    "verification_status": reel.verification_status,
                    "created_at": reel.created_at.isoformat(),
                }
            )

    # Sort by engagement
    trending.sort(key=lambda x: x["engagement"], reverse=True)

    return {"success": True, "trending": trending[:limit]}


def platform_summary():
    # Total counts
    total_users = User.query.count()
    total_posts = Post.query.count()
    total_reels = Reel.query.count()
    total_fact_checks = FactCheck.query.count()

    # Verification statistics
    verified_posts = Post.query.filter_by(verification_status="verified").count()
    disputed_posts = Post.query.filter_by(verification_status="disputed").count()

    verified_reels = Reel.query.filter_by(verification_status="verified").count()
    disputed_reels = Reel.query.filter_by(verification_status="disputed").count()

    total_verified = verified_posts + verified_reels
    total_disputed = disputed_posts + disputed_reels
    total_content = total_posts + total_reels

    # Recent activity (last 24 hours)
    last_24h = datetime.now(timezone.utc) - timedelta(hours=24)
    recent_posts = Post.query.filter(Post.created_at >= last_24h).count()
    recent_reels = Reel.query.filter(Reel.created_at >= last_24h).count()
    recent_users = User.query.filter(User.created_at >= last_24h).count()

    return {
        "success": True,
        "platform_stats": {
            "totals": {
                "users": total_users,
                "posts": total_posts,
                "reels": total_reels,
                "content": total_content,
                "fact_checks": total_fact_checks,
            },
            "verification": {
                "verified": total_verified,
                "disputed": total_disputed,
                "verification_rate": round(total_verified / total_content * 100, 1)
                if total_content > 0
                else 0,
            },
            "recent_24h": {
                "new_users": recent_users,
                "new_posts": recent_posts,
                "new_reels": recent_reels,
            },
        },
    }


def growth(user_id, days):
    start_date = datetime.now(timezone.utc) - timedelta(days=days)

    # Get daily content count
    # Use strftime for SQLite compatibility
    daily_posts = (
        db.session.query(
            func.strftime("%Y-%m-%d", Post.created_at).label("date"),
            func.count(Post.id).label("count"),
        )
        .filter(Post.user_id == user_id, Post.created_at >= start_date)
        .group_by(func.strftime("%Y-%m-%d", Post.created_at))
        .all()
    )

    daily_reels = (
        db.session.query(
            func.strftime("%Y-%m-%d", Reel.created_at).label("date"),
            func.count(Reel.id).label("count"),
        )
        .filter(Reel.user_id == user_id, Reel.created_at >= start_date)
        .group_by(func.strftime("%Y-%m-%d", Reel.created_at))
        .all()
    )

    # Combine and format
    growth_data = {}
    for record in daily_posts:
        date_str = record.date  # Already in YYYY-MM-DD format from strftime
        growth_data[date_str] = {"posts": record.count, "reels": 0}

    for record in daily_reels:
        date_str = record.date  # Already in YYYY-MM-DD format from strftime
        if date_str in growth_data:
            growth_data[date_str]["reels"] = record.count
        else:
            growth_data[date_str] = {"posts": 0, "reels": record.count}

    # Convert to list format
    growth_list = [
        {
            "date": date,
            "posts": data["posts"],
            "reels": data["reels"],
            "total": data["posts"] + data["reels"],
        }
        for date, data in sorted(growth_data.items())
    ]

    return {"success": True, "growth_data": growth_list}


def user_summary(user_id, days):
    start_date = datetime.now(timezone.utc) - timedelta(days=days)

    user = User.query.get_or_404(user_id)

    # Get posts and reels
    posts = (
        Post.query.filter_by(user_id=user_id)
        .filter(Post.created_at >= start_date)
        .all()
    )
    reels = (
        Reel.query.filter_by(user_id=user_id)
        .filter(Reel.created_at >= start_date)
        .all()
    )

    # Total counts
    total_posts = len(posts)
    total_reels = len(reels)
    total_content = total_posts + total_reels

    # Engagement metrics (use denormalized counts)
    total_likes = sum(post.likes_count for post in posts) + sum(
        reel.likes_count for reel in reels
    )
    total_comments = sum(post.comments_count for post in posts) + sum(
        reel.comments_count for reel in reels
    )

    # Engagement rate (likes + comments per post)
    avg_engagement_rate = (
        (total_likes + total_comments) / total_content * 100 if total_content > 0 else 0
    )
    avg_likes_per_post = total_likes / total_content if total_content > 0 else 0
    avg_comments_per_post = total_comments / total_content if total_content > 0 else 0

    # Fact-check statistics
    verified_count = sum(1 for p in posts if p.verification_status == "verified") + sum(
        1 for r in reels if r.verification_status == "verified"
    )
    disputed_count = sum(1 for p in posts if p.verification_status == "disputed") + sum(
        1 for r in reels if r.verification_status == "disputed"
    )
    unverified_count = sum(
        1 for p in posts if p.verification_status == "unverified"
    ) + sum(1 for r in reels if r.verification_status == "unverified")
    pending_count = sum(1 for p in posts if p.verification_status == "pending") + sum(
        1 for r in reels if r.verification_status == "pending"
    )
    not_applicable_count = sum(
        1 for p in posts if p.verification_status == "not_applicable"
    ) + sum(1 for r in reels if r.verification_status == "not_applicable")

    # Growth metrics (use denormalized counts)
    followers_count = user.followers_count
    following_count = user.following_count

    # Top performing content (use denormalized counts)
    all_content = []
    for post in posts:
        likes_count = post.likes_count
        comments_count = post.comments_count
        total_engagement = likes_count + comments_count
        engagement_rate = (total_engagement / (user.followers_count or 1)) * 100

        all_content.append(
            {
                "type": "post",
                "id": post.id,
                "caption": post.caption[:100] if post.caption else "",
                "likes_count": likes_count,
                "comments_count": comments_count,
                "engagement_rate": round(engagement_rate, 2),
                "created_at": post.created_at.isoformat(),
            }
        )
    for reel in reels:
        likes_count = reel.likes_count
        comments_count = reel.comments_count
        total_engagement = likes_count + comments_count
        engagement_rate = (total_engagement / (user.followers_count or 1)) * 100

        all_content.append(
            {
                "type": "reel",
                "id": reel.id,
                "caption": reel.caption[:100] if reel.caption else "",
                "likes_count": likes_count,
                "comments_count": comments_count,
                "engagement_rate": round(engagement_rate, 2),
                "created_at": reel.created_at.isoformat(),
            }
        )

    # Sort by engagement
    top_content = sorted(
        all_content,
        key=lambda x: x["likes_count"] + x["comments_count"],
        reverse=True,
    )[:10]

    return {
        "content_stats": {
            "total_posts": total_posts,
            "total_reels": total_reels,
            "total_content": total_content,
        },
        "engagement_stats": {
            "total_likes": total_likes,
            "total_comments": total_comments,
            "avg_engagement_rate": round(avg_engagement_rate, 2),
            "avg_likes_per_post": round(avg_likes_per_post, 2),
            "avg_comments_per_post": round(avg_comments_per_post, 2),
        },
        "verification_stats": {
            "verified_count": verified_count,
            "disputed_count": disputed_count,
            "unverified_count": unverified_count,
            "pending_count": pending_count,
            "not_applicable_count": not_applicable_count,
            "verification_rate": round(verified_count / total_content * 100, 1)
            if total_content > 0
            else None,
        },
        "audience_stats": {
            "followers_count": followers_count,
            "following_count": following_count,
        },
        "top_content": top_content,
    }
