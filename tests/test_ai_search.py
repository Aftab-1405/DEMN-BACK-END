"""AI search SQL budgets and latest-fact-check semantics."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import event

from app import db
from app.models import FactCheck, Post, Reel, User
from app.modules.search.embeddings import EmbeddingService
from app.modules.search.service import AiSearchService


class FixedEmbeddings(EmbeddingService):
    def __init__(self):
        pass

    def generate_query_embedding(self, query):
        return [1, 0]


@pytest.fixture
def author(application, monkeypatch):
    monkeypatch.setattr(
        AiSearchService, "_load_embedding_service", lambda self: FixedEmbeddings()
    )
    with application.app_context():
        user = User(
            username="sample", email="sample@example.org", password_hash="unused"
        )
        db.session.add(user)
        db.session.flush()
        yield user
        db.session.rollback()


def add_item(model, author, index, statuses=()):
    date = datetime(2025, 1, 1) + timedelta(minutes=index)
    fields = {"image_url": "/image"} if model is Post else {"video_url": "/video"}
    item = model(
        user_id=author.id,
        verification_status="flagged",
        caption="mountains",
        created_at=date,
        embedding="[1, 0]",
        **fields,
    )
    db.session.add(item)
    db.session.flush()
    for offset, status in enumerate(statuses):
        key = "post_id" if model is Post else "reel_id"
        db.session.add(
            FactCheck(
                **{key: item.id},
                status=status,
                created_at=date + timedelta(seconds=offset),
            )
        )
    db.session.flush()
    return item


def search(author, query, budget):
    sql = []

    def count(conn, cursor, statement, *args):
        sql.append(statement)

    engine = db.engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        data, hit = AiSearchService(
            user=author, query=query, gemini_api_key="offline"
        ).run()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert not hit
    assert 0 < len(sql) <= budget
    return data["results"]


@pytest.mark.parametrize("size", [4, 60])
@pytest.mark.parametrize(
    "query,budget", [("mountains", 4), ("latest", 2), ("mountains disputed", 4)]
)
def test_bounded_sql_with_missing_and_multiple_checks(author, size, query, budget):
    for i in range(size):
        add_item(
            Post if i % 2 == 0 else Reel,
            author,
            i,
            ("pending", "flagged") if i % 4 < 2 else (),
        )
    results = search(author, query, budget)
    assert len(results) == min(20, size // 2 if "disputed" in query else size)
    assert all(row["user_id"] == author.id for row in results)
    if "disputed" in query:
        assert all(row["fact_check"]["status"] == "flagged" for row in results)
    else:
        assert any(row["fact_check"] is None for row in results)


@pytest.mark.parametrize("model,kind", [(Post, "post"), (Reel, "reel")])
@pytest.mark.parametrize("semantic", [False, True])
def test_filter_latest_check_before_limiting(
    author, monkeypatch, model, kind, semantic
):
    monkeypatch.setattr(AiSearchService, "AI_SEARCH_DEFAULT_CANDIDATE_LIMIT", 1)
    match = add_item(model, author, 0, ("verified", "FLAGGED"))
    add_item(model, author, 1, ("flagged", "verified"))
    add_item(model, author, 2)
    query = f"latest 1 {kind} disputed" + (" mountains" if semantic else "")
    results = search(author, query, 2 if semantic else 1)
    assert [(row["content_type"], row["id"]) for row in results] == [(kind, match.id)]
    assert results[0]["fact_check"]["status"] == "FLAGGED"


def test_latest_check_tie_breaks_by_id(author):
    item = add_item(Post, author, 0, ("verified",))
    db.session.add(
        FactCheck(post_id=item.id, status="flagged", created_at=item.created_at)
    )
    db.session.flush()
    assert search(author, "latest post", 1)[0]["fact_check"]["status"] == "flagged"


@pytest.mark.parametrize("model", [Post, Reel])
def test_omitted_check_still_loads_latest_for_non_search_callers(author, model):
    item = add_item(model, author, 1, ("pending", "verified"))
    assert item.to_dict()["fact_check"]["status"] == "verified"
