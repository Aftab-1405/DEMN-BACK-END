"""Public contracts captured from main at 99c8673, before modularization."""

import json
from pathlib import Path

import pytest
from flask_jwt_extended import create_access_token

from app import db, tasks

CONTRACT = json.loads(Path(__file__).with_name("contracts.json").read_text())


def get(application, path, user_id=1):
    with application.app_context():
        token = create_access_token(identity=str(user_id))
    response = application.test_client().get(
        "/api/" + path, headers={"Authorization": "Bearer " + token}
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def test_registered_routes(application):
    rules = sorted(
        f"{rule.endpoint} {','.join(sorted(rule.methods))} {rule.rule}"
        for rule in application.url_map.iter_rules()
    )
    assert rules == CONTRACT["routes"]


def test_worker_entrypoints():
    assert {name: getattr(tasks, name).name for name in tasks.__all__} == CONTRACT[
        "tasks"
    ]


def test_model_registry(application):
    assert sorted(db.metadata.tables) == CONTRACT["tables"]


@pytest.mark.parametrize(
    "path,key",
    [
        ("posts/", "posts"),
        ("reels/", "reels"),
        ("social/feed", "feed"),
        ("social/explore", "explore"),
    ],
)
def test_feed_contract(application, path, key):
    data = get(application, path)
    assert set(data) == {key, "total", "current_page", "pages"}
    assert data["total"] == len(data[key]) == (2 if path.startswith("social") else 1)
    for item in data[key]:
        assert item["verification_status"] == "verified"
        assert item["author"]["username"] == "author"
        if "image_url" in item:
            assert item["is_liked"] is True
            assert item["fact_check"]["status"] == "verified"
        else:
            assert item["is_liked"] is False
            assert item["fact_check"] is None


def test_explore_pagination(application):
    first = get(application, "social/explore?per_page=1")
    second = get(application, "social/explore?per_page=1&page=2")
    assert first["pages"] == 2
    assert first["explore"][0]["type"] == "reel"
    assert second["explore"][0]["type"] == "post"


def test_user_summary(application):
    data = get(application, "analytics/user/2", user_id=2)
    assert data["content_stats"] == {
        "total_posts": 2,
        "total_reels": 1,
        "total_content": 3,
    }
    assert data["engagement_stats"]["total_likes"] == 3
    assert data["top_content"][0]["type"] == "reel"


@pytest.mark.parametrize(
    "path",
    [
        "analytics/user/1/growth",
        "analytics/platform",
        "analytics/trending",
        "analytics/fact-check-stats",
        "notifications",
        "users/author",
        "auth/me",
        "health",
        "health/database",
        "health/cors",
        "auth/password-requirements",
    ],
)
def test_json_endpoints(application, path):
    assert isinstance(get(application, path), dict)
