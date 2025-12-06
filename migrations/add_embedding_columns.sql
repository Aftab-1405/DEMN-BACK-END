-- Migration: Add embedding columns to posts and reels tables
-- Date: 2024-11-26
-- Purpose: Enable vector-based semantic search using Gemini embeddings
-- Database: PostgreSQL (Neon)

-- Add embedding columns to posts table
ALTER TABLE posts 
ADD COLUMN embedding TEXT NULL,
ADD COLUMN embedding_model VARCHAR(50) NULL DEFAULT 'text-embedding-004',
ADD COLUMN embedding_task_type VARCHAR(50) NULL DEFAULT 'retrieval_document',
ADD COLUMN embedding_updated_at TIMESTAMP NULL;

-- Add embedding columns to reels table
ALTER TABLE reels 
ADD COLUMN embedding TEXT NULL,
ADD COLUMN embedding_model VARCHAR(50) NULL DEFAULT 'text-embedding-004',
ADD COLUMN embedding_task_type VARCHAR(50) NULL DEFAULT 'retrieval_document',
ADD COLUMN embedding_updated_at TIMESTAMP NULL;

-- Add index on embedding_updated_at for efficient queries
CREATE INDEX idx_posts_embedding_updated ON posts(embedding_updated_at);
CREATE INDEX idx_reels_embedding_updated ON reels(embedding_updated_at);

-- Note: Embeddings will be generated in background for existing content
-- Use the generate_embeddings_for_existing_content task

