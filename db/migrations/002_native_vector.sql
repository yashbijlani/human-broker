CREATE EXTENSION IF NOT EXISTS vector;
DROP INDEX IF EXISTS ix_projection_embedding_hnsw;
ALTER TABLE search_projections
  ALTER COLUMN embedding TYPE vector(64)
  USING CASE
    WHEN embedding IS NULL THEN NULL
    ELSE translate(embedding::text, ' ', '')::vector(64)
  END;
CREATE INDEX IF NOT EXISTS ix_projection_embedding_hnsw
  ON search_projections USING hnsw (embedding vector_cosine_ops);
