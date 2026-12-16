-- Switch all processes to AI_SEARCH_BACKEND=python before running this.
-- The original JSON embeddings and the shared vector extension are retained.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE posts DROP COLUMN IF EXISTS embedding_vector;
ALTER TABLE reels DROP COLUMN IF EXISTS embedding_vector;
DROP FUNCTION IF EXISTS demn_search_vector_768(text);
COMMIT;
