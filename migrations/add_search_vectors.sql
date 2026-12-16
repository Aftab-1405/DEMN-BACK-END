-- Run once on PostgreSQL 12+ after the text embedding columns exist.
-- Adding stored generated columns rewrites both tables. Use a maintenance window.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE EXTENSION IF NOT EXISTS vector;

-- Invalid legacy values must not abort migration or future embedding writes.
CREATE OR REPLACE FUNCTION demn_search_vector_768(raw_embedding text)
RETURNS vector
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE AS $$
DECLARE
    parsed vector(768);
BEGIN
    parsed := raw_embedding::vector(768);
    IF vector_norm(parsed) = 0 THEN
        RETURN NULL;
    END IF;
    RETURN parsed;
EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
    RETURN NULL;
END;
$$;

ALTER TABLE posts ADD COLUMN IF NOT EXISTS embedding_vector vector(768)
    GENERATED ALWAYS AS (demn_search_vector_768(embedding)) STORED;
ALTER TABLE reels ADD COLUMN IF NOT EXISTS embedding_vector vector(768)
    GENERATED ALWAYS AS (demn_search_vector_768(embedding)) STORED;
COMMIT;
