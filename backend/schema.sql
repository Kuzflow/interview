CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id bigserial PRIMARY KEY,
    filename text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes > 0),
    payload bytea,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    progress smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    error text,
    CHECK (status NOT IN ('queued', 'running') OR payload IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS chunks (
    id bigserial PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index integer NOT NULL CHECK (chunk_index > 0),
    content text NOT NULL CHECK (content <> ''),
    summary text NOT NULL,
    keywords text NOT NULL,
    metadata jsonb NOT NULL,
    UNIQUE (document_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS chunk_vectors (
    id bigserial PRIMARY KEY,
    chunk_id bigint NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    kind text NOT NULL,
    text text NOT NULL,
    embedding vector(1024) NOT NULL,
    UNIQUE (chunk_id, kind)
);

CREATE TABLE IF NOT EXISTS questions (
    id bigserial PRIMARY KEY,
    question text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 2000),
    answer text,
    sources jsonb NOT NULL DEFAULT '[]',
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    progress smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    created_at timestamptz NOT NULL DEFAULT now(),
    error text,
    CHECK (status <> 'ready' OR answer IS NOT NULL)
);
