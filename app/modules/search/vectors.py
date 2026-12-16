"""Exact cosine ranking across one author's matching posts and reels."""

import math

from flask import current_app
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import func, literal, literal_column, select, text, union_all

from app.models import Post, Reel, db
from app.modules.search import repository

DIMENSIONS = 768
# Only use the native path when both generated columns are ready. Keep them
# outside ORM metadata so create_all and pre-migration reads stay compatible.
PROBE = text("""
    SELECT count(*) = 2
    FROM pg_catalog.pg_attribute
    WHERE attrelid IN (to_regclass('posts'), to_regclass('reels'))
      AND attname = 'embedding_vector' AND NOT attisdropped
      AND attgenerated = 's' AND atttypmod = 768
      AND atttypid = to_regtype('vector')
""")


def enabled():
    mode = current_app.config.get("AI_SEARCH_BACKEND", "auto")
    if mode == "python":
        return False
    if mode not in {"auto", "pgvector"}:
        raise ValueError("AI_SEARCH_BACKEND must be auto, python or pgvector")
    if db.engine.dialect.name != "postgresql":
        if mode == "pgvector":
            raise RuntimeError("pgvector search requires PostgreSQL")
        return False
    state = current_app.extensions
    if "demn_pgvector_ready" not in state:
        state["demn_pgvector_ready"] = db.session.scalar(PROBE)
    if mode == "pgvector" and not state["demn_pgvector_ready"]:
        raise RuntimeError(
            "Apply migrations/add_search_vectors.sql and restart the API"
        )
    return state["demn_pgvector_ready"]


def ranking_statement(user_id, intent, content_types, embedding, limit):
    if (
        len(embedding) != DIMENSIONS
        or not all(math.isfinite(x) for x in embedding)
        or not any(embedding)
    ):
        raise ValueError("Expected a nonzero finite 768-dimensional query vector")

    parts = []
    for kind, model in (("post", Post), ("reel", Reel)):
        if kind not in content_types:
            continue
        # Only these two fixed ORM table names are used as identifiers.
        vector = literal_column(
            f"{model.__tablename__}.embedding_vector", VECTOR(DIMENSIONS)
        )
        query = repository.candidate_query(
            model, user_id, intent.fact_check_status, embeddings_only=True
        )
        query = repository.apply_filters(query, model, intent)
        part = query.filter(vector.isnot(None)).with_entities(
            model.id.label("id"),
            literal(kind).label("kind"),
            model.created_at.label("created_at"),
            vector.cosine_distance(embedding).label("distance"),
        )
        parts.append(part.statement)

    # Exact search avoids approximate index misses for selective author/status filters.
    # COUNT OVER preserves the response stats without a second round trip.
    candidates = union_all(*parts).subquery()
    c = candidates.c
    time_order = c.created_at.asc() if intent.order == "asc" else c.created_at.desc()
    return (
        select(c.id, c.kind, c.distance, func.count().over().label("total"))
        .order_by(c.distance, c.kind, time_order, c.id)
        .limit(limit)
    )


def rank(user_id, intent, content_types, embedding, limit):
    statement = ranking_statement(user_id, intent, content_types, embedding, limit)
    rows = db.session.execute(statement).all()
    scores = [(r.id, r.kind, 1.0 - r.distance) for r in rows]
    return scores, rows[0].total if rows else 0
