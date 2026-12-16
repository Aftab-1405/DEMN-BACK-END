"""Run the actual SQLAlchemy ranking SQL on disposable PostgreSQL via PGlite.

From the repository root, install the optional development dependencies listed
in docs/native-vector-search.md, then run with PYTHONPATH set to the repo root.
"""

import argparse
import json
import subprocess
from pathlib import Path
from statistics import median
from time import perf_counter
from types import SimpleNamespace

from flask import Flask
from sqlalchemy.dialects import postgresql

from app import db
from app.models import Post, Reel
from app.modules.search import vectors
from app.modules.search.embeddings import EmbeddingService
from app.modules.search.service import AiSearchService

QUERY_VECTOR = [1.0] + [0.0] * 767
RUNS = 7


def sql(statement):
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def queries():
    service = AiSearchService(
        user=SimpleNamespace(id=1), query="mountains", gemini_api_key="offline"
    )
    plain = service._parse_structured_intent("mountains")
    filtered = service._parse_structured_intent("disputed mountains")

    def native(intent, types):
        return sql(vectors.ranking_statement(1, intent, types, QUERY_VECTOR, 20))

    return {
        "probe": sql(vectors.PROBE),
        "python": [
            sql(
                service._build_content_query(
                    model,
                    plain,
                    require_embeddings=True,
                    candidate_limit=service.AI_SEARCH_DEFAULT_CANDIDATE_LIMIT,
                ).statement
            )
            for model in (Post, Reel)
        ],
        "native": native(plain, {"post", "reel"}),
        "filtered": native(filtered, {"post", "reel"}),
        "posts": native(plain, {"post"}),
        "runs": RUNS,
    }


def run():
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
    db.init_app(app)
    with app.app_context():
        statements = queries()
    result = subprocess.run(
        ["node", str(Path(__file__).with_suffix(".mjs"))],
        input=json.dumps(statements),
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-1500:])
    report = json.loads(result.stdout)
    scorer = object.__new__(
        EmbeddingService
    )  # Local cosine scoring needs no Gemini client.
    for case in report["cases"]:
        groups = case.pop("groups")
        raw = [(SimpleNamespace(**row)) for group in groups for row in group]
        case["json_embedding_bytes"] = sum(len(row.embedding.encode()) for row in raw)
        case["python_rows"] = len(raw)
        posts = raw[: len(groups[0])]
        reels = raw[len(groups[0]) :]
        samples = []
        service = AiSearchService(
            user=SimpleNamespace(id=1), query="mountains", gemini_api_key="offline"
        )
        for run in range(RUNS + 1):
            start = perf_counter()
            candidates = service._prepare_embeddings(posts, reels)
            best = scorer.batch_similarity_search(QUERY_VECTOR, candidates)[:20]
            elapsed = (perf_counter() - start) * 1000
            if run:
                samples.append(round(elapsed, 3))
        ranked = case.pop("ranked")
        assert [(i, k) for i, k, _ in best] == [(r["id"], r["kind"]) for r in ranked]
        assert all(
            abs(score - (1 - row["distance"])) < 1e-5
            for (_, _, score), row in zip(best, ranked)
        )
        case["matching_top_ids"] = len(best)
        case["python_score_ms"] = samples
        for field in ["python_read_ms", "python_score_ms", "native_rank_ms"]:
            case["median_" + field] = median(case[field])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(run(), indent=2) + "\n")
