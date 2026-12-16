# AI search query reduction

At 1,000 items, an uncached semantic search dropped from **1,011 SQL statements to 5**.
Median Flask request time fell from **455.57 ms to 135.22 ms** in this local run.
The counts include the username lookup. The timings exclude network and Gemini latency.

| Items per author | Query | Results | SQL before → after | Median ms before → after | Time saved |
| ---: | --- | ---: | ---: | ---: | ---: |
| 10 | mountains | 10 | 19 → 5 | 8.13 → 5.59 | 31.2% |
| 10 | latest | 10 | 15 → 3 | 5.14 → 3.03 | 41.1% |
| 10 | mountains disputed | 5 | 17 → 5 | 7.64 → 4.67 | 38.9% |
| 100 | mountains | 20 | 112 → 5 | 49.72 → 19.70 | 60.4% |
| 100 | latest | 20 | 51 → 3 | 20.81 → 4.54 | 78.2% |
| 100 | mountains disputed | 20 | 107 → 5 | 45.18 → 14.06 | 68.9% |
| 1,000 | mountains | 20 | 1,011 → 5 | 455.57 → 135.22 | 70.3% |
| 1,000 | latest | 20 | 51 → 3 | 16.50 → 3.64 | 77.9% |
| 1,000 | mountains disputed | 20 | 1,007 → 5 | 375.69 → 75.53 | 79.9% |

## What changed

The old candidate loop fetched the latest fact check separately for every item,
even for searches without a status filter. Serialization could issue a second
lookup for a missing check. The new search repository selects IDs and embeddings
for scoring. It joins the latest fact check when status filtering is required
and when loading returned content. Ties use the highest check ID. An explicit
missing check now skips the serializer lookup. Omitting the argument retains
the fallback for other callers.

For mixed semantic searches, one author lookup, two candidate reads and up to
two result reads give a maximum of five statements in the measured path.
Structured searches skip the separate scoring step. Database work inside each
statement, JSON decoding and vector comparisons can still grow with input size.

## Evidence and limits

- Baseline commit `6916b9a97e2467582cc8de0ad09499bb94bd3fbe` and the revision containing this report ran the [same benchmark](../helper-scripts/benchmark_ai_search.py).
- [Raw timings, SQL counts and SHA-256 hashes](ai-search-samples.json) cover seven measured requests per case after one warm-up. Each request returned HTTP 200 and a cache miss. The script counts SQLAlchemy cursor executions for the entire Flask test-client request.
- All nine comparisons had identical hashes for sorted JSON responses, including ranking, scores and serialized fact checks. A separate regression case intentionally changes the result. For `latest 1 post disputed`, the newest item had no check, the next had been cleared, and the oldest was flagged. The baseline returned no results. Filtering the latest status before applying the limit returned the flagged post.
- Each author has equal numbers of posts and reels with seeded 768-dimensional embeddings. One in five items lacks a fact check. The rest have two checks. A fixed query vector replaces the external API call. The application performs its normal parsing, similarity scoring, ranking and serialization.
- Python 3.12.16, Flask 3.0.3, SQLAlchemy 2.0.36, NumPy 2.5.5, SQLite 3.55.0 in memory. Single client, local runs. PostgreSQL queries were compiled only. The workspace disallowed the local server socket. Production latency, concurrency and PostgreSQL query plans remain unmeasured.

## Reproduce

Run from the repository root in a Bash shell with the project dependencies installed.
The second checkout provides the baseline application code for the same benchmark script.

```bash
baseline=$(mktemp -d)
git worktree add --detach "$baseline" 6916b9a97e2467582cc8de0ad09499bb94bd3fbe
PYTHONPATH="$baseline" python helper-scripts/benchmark_ai_search.py --output before.json
PYTHONPATH="$PWD" python helper-scripts/benchmark_ai_search.py --output after.json
git worktree remove "$baseline"
python -m pytest -q tests/test_ai_search.py
```

Compare the `sql`, `median_ms` and `sha256` fields for matching sizes and queries.
Timing varies by machine. [Regression tests](../tests/test_ai_search.py) enforce SQL
budgets without relying on elapsed-time thresholds.
