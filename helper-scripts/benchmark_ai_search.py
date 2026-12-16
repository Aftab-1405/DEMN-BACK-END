"""Measure uncached Flask AI search requests against a disposable database.

Run with the target checkout on PYTHONPATH. No external databases or AI providers are used.
"""

import argparse
import hashlib
import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from flask_jwt_extended import create_access_token
from sqlalchemy import event

from app import create_app, db
from app.models import FactCheck, Post, Reel, User
from app.modules.search.embeddings import EmbeddingService
from app.modules.search.service import AiSearchService
from config import Config, config

VECTOR = [1.0] * 768
SIZES = (10, 100, 1000)


class LocalEmbeddings(EmbeddingService):
    def __init__(self):
        pass

    def generate_query_embedding(self, query):
        return VECTOR


def seed(size):
    now = datetime(2025, 1, 1)
    rng = random.Random(size)
    user = User(
        username=f"sample{size}",
        email=f"u{size}@example.org",
        password_hash="unused",
        created_at=now,
        updated_at=now,
    )
    db.session.add(user)
    db.session.flush()
    for i in range(size):
        model, key, media = (
            (Post, "post_id", {"image_url": "/image"})
            if i % 2 == 0
            else (Reel, "reel_id", {"video_url": "/video"})
        )
        stamp = now + timedelta(seconds=i)
        vector = [round(rng.uniform(0.5, 1.5), 4) for _ in VECTOR]
        item = model(
            user_id=user.id,
            caption="mountains",
            verification_status="flagged",
            created_at=stamp,
            updated_at=stamp,
            embedding=json.dumps(vector),
            **media,
        )
        db.session.add(item)
        db.session.flush()
        if i % 5:
            for offset, status in enumerate(
                ["pending", "flagged" if i % 3 else "verified"]
            ):
                db.session.add(
                    FactCheck(
                        **{key: item.id},
                        status=status,
                        created_at=stamp + timedelta(seconds=offset),
                    )
                )
    db.session.commit()


def measure(client, engine, headers, size, query, repeats):
    statements = 0

    def count(*args):
        nonlocal statements
        statements += 1

    samples = []
    event.listen(engine, "before_cursor_execute", count)
    try:
        for run in range(repeats + 1):
            statements = 0
            start = perf_counter()
            response = client.post(
                f"/api/users/sample{size}/ai-search",
                headers=headers,
                json={"query": query},
            )
            elapsed = (perf_counter() - start) * 1000
            assert (
                response.status_code == 200 and response.headers["X-Cache"] == "MISS"
            ), response.data
            body = response.get_json()
            assert body["total"] > 0
            digest = hashlib.sha256(
                json.dumps(body, sort_keys=True).encode()
            ).hexdigest()
            if run == 0:
                expected = (statements, digest)
            else:
                assert (statements, digest) == expected
                samples.append(round(elapsed, 2))
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return dict(
        size=size,
        query=query,
        results=body["total"],
        sql=statements,
        median_ms=median(samples),
        samples_ms=samples,
        sha256=digest,
    )


def run(repeats):
    class BenchConfig(Config):
        SQLALCHEMY_DATABASE_URI = "sqlite://"
        SQLALCHEMY_ENGINE_OPTIONS = {}
        TESTING = True
        GEMINI_API_KEY = "offline-benchmark"
        CORS_ORIGINS = ["https://benchmark.example.org"]
        CACHE_TYPE = "NullCache"
        CACHE_OPTIONS = {}
        RATELIMIT_ENABLED = False
        JWT_SECRET_KEY = "for-local-disposable-benchmark-only"

    config["benchmark"] = BenchConfig
    app = create_app("benchmark")
    with app.app_context():
        engine = db.engine
        for size in SIZES:
            seed(size)
        version = ".".join(map(str, engine.dialect.server_version_info))
        headers = {"Authorization": "Bearer " + create_access_token(identity="1")}
    client = app.test_client()
    with patch.object(
        AiSearchService, "_load_embedding_service", return_value=LocalEmbeddings()
    ):
        rows = [
            measure(client, engine, headers, size, query, repeats)
            for size in SIZES
            for query in ("mountains", "latest", "mountains disputed")
        ]
    engine.dispose()
    return dict(database=engine.dialect.name, version=version, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = run(args.repeats)
    args.output.write_text(json.dumps(data, indent=2) + "\n")
