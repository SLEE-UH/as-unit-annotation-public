CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS transcript_chunks (
    chunk_id UUID PRIMARY KEY,
    transcript_id UUID NOT NULL REFERENCES transcripts(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    start_char INTEGER NOT NULL CHECK (start_char >= 0),
    end_char INTEGER NOT NULL CHECK (end_char > start_char),
    content TEXT NOT NULL,
    content_hash CHAR(64) NOT NULL,
    embedding vector(1536) NOT NULL,
    UNIQUE (transcript_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS transcript_chunks_embedding_hnsw
    ON transcript_chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS transcript_chunks_transcript_id
    ON transcript_chunks (transcript_id);
