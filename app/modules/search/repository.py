"""SQL for search candidates and ranked results, scoped to a single author."""

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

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
        .options(joinedload(model.author))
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
