"""SQL for search candidates and ranked results, scoped to a single author."""

from sqlalchemy import func, select
from sqlalchemy.orm import defer, joinedload

from app.models import FactCheck, Post, Reel


def _with_latest_check(query, model):
    # Resolve the latest row first. Filtering inside this subquery would allow
    # an older matching check to override a more recent status change.
    key = {Post: FactCheck.post_id, Reel: FactCheck.reel_id}[model]
    latest_id = (
        select(FactCheck.id)
        .where(key == model.id)
        .order_by(FactCheck.created_at.desc().nulls_last(), FactCheck.id.desc())
        .limit(1)
        .correlate(model)
        .scalar_subquery()
    )
    return query.outerjoin(FactCheck, FactCheck.id == latest_id)


def result_query(model, user_id):
    query = model.query.filter(model.user_id == user_id)
    return (
        _with_latest_check(query, model)
        .add_entity(FactCheck)
        .options(joinedload(model.author), defer(model.embedding))
    )


def candidate_query(model, user_id, status, *, embeddings_only):
    if embeddings_only:
        # The scorer only needs these two columns. Without a status filter,
        # defer all fact-check work until the top matches are known.
        query = model.query.with_entities(model.id, model.embedding).filter(
            model.user_id == user_id, model.embedding.isnot(None)
        )
        if status:
            query = _with_latest_check(query, model)
    else:
        query = result_query(model, user_id)
    if status:
        query = query.filter(func.lower(FactCheck.status) == status.lower())
    return query


def apply_filters(query, model, intent):
    """Use the same content predicates in structured, Python and vector searches."""
    if intent.verification_status:
        query = query.filter(model.verification_status == intent.verification_status)

    if intent.processing_status and hasattr(model, "processing_status"):
        query = query.filter(model.processing_status == intent.processing_status)

    if intent.is_edited is not None and hasattr(model, "is_edited"):
        query = query.filter(model.is_edited.is_(intent.is_edited))

    if intent.date_from:
        query = query.filter(model.created_at >= intent.date_from)

    if intent.date_to:
        query = query.filter(model.created_at <= intent.date_to)

    if intent.min_likes is not None and hasattr(model, "likes_count"):
        query = query.filter(model.likes_count >= intent.min_likes)

    if intent.max_likes is not None and hasattr(model, "likes_count"):
        query = query.filter(model.likes_count <= intent.max_likes)

    if intent.min_comments is not None and hasattr(model, "comments_count"):
        query = query.filter(model.comments_count >= intent.min_comments)

    if intent.max_comments is not None and hasattr(model, "comments_count"):
        query = query.filter(model.comments_count <= intent.max_comments)

    return query
