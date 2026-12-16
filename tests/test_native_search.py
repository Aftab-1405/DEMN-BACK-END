"""Exercise backend selection and the search service's pgvector branch."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.dialects import postgresql

from app import db
from app.models import User
from app.modules.search import vectors
from app.modules.search.service import AiSearchService


@pytest.fixture
def service(application, monkeypatch):
    monkeypatch.setitem(application.config, "AI_SEARCH_BACKEND", "auto")
    with application.app_context():
        yield AiSearchService(
            user=db.session.get(User, 2), query="mountains", gemini_api_key="offline"
        )


def test_auto_on_sqlite_and_forced_mode(service, application, monkeypatch):
    assert not vectors.enabled()
    monkeypatch.setitem(application.config, "AI_SEARCH_BACKEND", "pgvector")
    with pytest.raises(RuntimeError, match="requires PostgreSQL"):
        vectors.enabled()


@pytest.mark.parametrize("present", [True, False])
def test_probe_once_per_application(service, application, monkeypatch, present):
    monkeypatch.setattr(db.engine.dialect, "name", "postgresql")
    probe = Mock(return_value=present)
    monkeypatch.setattr(db.session, "scalar", probe)
    monkeypatch.setattr(application, "extensions", application.extensions.copy())
    assert vectors.enabled() is present
    assert vectors.enabled() is present
    probe.assert_called_once_with(vectors.PROBE)
    monkeypatch.setitem(application.config, "AI_SEARCH_BACKEND", "python")
    assert not vectors.enabled()


@pytest.mark.parametrize(
    "bad", [[1], [0] * 768, [float("nan")] * 768, [float("inf")] * 768]
)
def test_invalid_query_vector(service, bad):
    intent = service._parse_structured_intent(service.query)
    with pytest.raises(ValueError, match="768"):
        vectors.ranking_statement(2, intent, {"post"}, bad, 20)


def test_native_ranking_preserves_scope_and_latest_status(service):
    intent = service._parse_structured_intent("mountains disputed")
    stmt = vectors.ranking_statement(2, intent, {"post", "reel"}, [0.5] * 768, 20)
    sql = str(stmt.compile(dialect=postgresql.dialect()))
    assert sql.count("<=>") == 2
    assert sql.count("user_id =") == 2
    assert sql.count("lower(fact_checks.status)") == 2
    assert "UNION ALL" in sql and "count(*) OVER" in sql
    assert "posts.embedding AS" not in sql and "reels.embedding AS" not in sql
    assert sql.count("LIMIT") == 3  # two latest-check subqueries, one global limit


def test_rank_converts_cosine_distances(service, monkeypatch):
    execute = Mock()
    monkeypatch.setattr(db.session, "execute", execute)
    intent = service._parse_structured_intent(service.query)
    execute.return_value.all.return_value = [
        SimpleNamespace(id=9, kind="post", distance=0.125, total=600)
    ]
    assert vectors.rank(2, intent, {"post"}, [1] * 768, 20) == (
        [(9, "post", 0.875)],
        600,
    )
    execute.return_value.all.return_value = []
    assert vectors.rank(2, intent, {"post"}, [1] * 768, 20) == ([], 0)


def test_native_service_preserves_ranking_without_python_scoring(service, monkeypatch):
    embed = Mock()
    embed.generate_query_embedding.return_value = [1] * 768
    monkeypatch.setattr(service, "_load_embedding_service", lambda: embed)
    monkeypatch.setattr(vectors, "enabled", lambda: True)
    rank = Mock(
        return_value=([(1, "reel", 0.97), (1, "post", 0.95), (2, "post", 0.60)], 1200)
    )
    monkeypatch.setattr(vectors, "rank", rank)
    payload, hit = service.run()
    assert not hit
    embed.batch_similarity_search.assert_not_called()
    assert payload["optimization_stats"]["total_with_embeddings"] == 1200
    assert [(r["content_type"], r["id"]) for r in payload["results"]] == [
        ("reel", 1),
        ("post", 1),
    ]
    assert payload["results"][1]["fact_check"]["status"] == "verified"
    assert rank.call_args.args[0] == service.user.id


def test_structured_search_never_probes_pgvector(service, monkeypatch):
    service.query = "latest"
    probe = Mock()
    monkeypatch.setattr(vectors, "enabled", probe)
    assert service.run()[0]["search_method"] == "structured_filters"
    probe.assert_not_called()
