# Native vector search

PostgreSQL ranks one author's matching posts and reels in one query. The query
returns up to 20 IDs, content types, cosine distances and an eligible row count.
The API loads the selected records without their raw embeddings and keeps the
existing similarity thresholds, keyword checks and response fields. Structured
search does not invoke the vector path.

Exact search considers all eligible content, including items outside the Python
scorer's 500-per-type date window. This can change results and the reported
candidate count. It uses the existing author indexes and computes distances
over matching rows. Work still grows with the author's collection. No approximate
index is required. The benchmark below covers up to 1,000 items per author.

## Rollout

1. Install the updated Python requirements. The Python pgvector package supplies
   SQLAlchemy types. The PostgreSQL server also needs the vector extension
   available. Use PostgreSQL 12 or later and a compatible extension version.
2. Apply the [forward migration](../migrations/add_search_vectors.sql) after
   both existing text embedding columns are present. Check that the new column
   and helper function names are available. Use a maintenance window and allow
   disk space for a rewrite of both tables and their indexes. The migration
   acquires exclusive locks. The five-second lock timeout applies to acquisition,
   not rewrite duration. The database role needs permission to install the
   extension or an administrator must enable it first.
3. Check conversion counts below. Generated columns backfill from the original
   text and track inserts, updates and clears automatically. The existing workers
   keep writing JSON. Invalid, wrong-length and zero vectors are excluded. Review
   those records before enabling search. Conversion preserves existing model
   choices and does not re-embed old content.
4. Restart API processes after applying the migration. The default
   `AI_SEARCH_BACKEND=auto` checks both columns on the first uncached semantic
   request per application. SQLite and unmigrated PostgreSQL use Python.
   Set `AI_SEARCH_BACKEND=pgvector` to require the migration. In that mode
   missing support raises an error. Database errors are never silently retried
   using Python. Existing search responses may remain cached for up to 60 seconds.

```bash
python -m pip install -r requirements.txt
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/add_search_vectors.sql
```

```sql
SELECT 'posts' AS kind, count(embedding) AS original, count(embedding_vector) AS converted
FROM posts
UNION ALL
SELECT 'reels', count(embedding), count(embedding_vector) FROM reels;
```

For rollback set `AI_SEARCH_BACKEND=python` and restart all API processes.
That alone restores the earlier scorer. The optional
[reverse migration](../migrations/remove_search_vectors.sql) removes only the
generated columns and conversion function. Original JSON and the extension remain.

## Ranking benchmark

The [raw samples](pgvector-samples.json) compare the previous Python path
(commit `cfd5cbc`) with native SQL on the same data. Each cell shows a median
of seven measured runs after one warm-up. The two Python stages were timed
separately. The native query includes reading, scoring and returning ranked rows.

| Items | Python path, SQL reads | Python JSON decoding and scoring | Native query | Matching ranked IDs |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 0.851 ms | 1.235 ms | 1.018 ms | 10/10 |
| 100 | 1.557 ms | 12.443 ms | 1.413 ms | 20/20 |
| 1,000 | 9.798 ms | 127.964 ms | 7.292 ms | 20/20 |

The 1,000-item Python path read 3,091,596 bytes of JSON vector strings.
Native ranking returned 20 rows with zero document vectors. All compared
scores agreed within 0.00001. A separate test inserted a perfect match older
than the newest 500 posts. The original selection omitted it and native search
ranked it first. The script also checks deployment, repeat migration, rollback,
invalid data, updates, author isolation and latest fact-check status.

These measurements isolate ranking. They exclude Gemini, the HTTP request,
final hydration, real database network latency and concurrent users. The SQL
runs in embedded PostgreSQL 19 via PGlite 0.6.3 with pgvector 0.8.7, using
SQLAlchemy-compiled SQL with literal test values. The driver path on a deployed
PostgreSQL server was not tested. The dataset uses deterministic synthetic
768-dimensional vectors with two nonzero coordinates. The test establishes
ordering and data movement on this fixture, not production latency or recall.

## Reproduce locally

The benchmark uses Node only for the disposable database. The server and workers
do not depend on Node. Run these commands in a development checkout.

```bash
python -m pytest -q
npm install --no-save --no-package-lock @electric-sql/pglite@0.6.3 @electric-sql/pglite-pgvector@0.1.3
PYTHONPATH=. python helper-scripts/benchmark_pgvector.py --output pgvector-local.json
```
