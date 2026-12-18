CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    document_id TEXT NOT NULL,
    version INT NOT NULL,
    title TEXT,
    scope TEXT,
    tenant_id TEXT,
    status TEXT,
    source_kind TEXT,
    full_text TEXT,
    PRIMARY KEY (document_id, version)
);

CREATE TABLE chunks (
    id BIGSERIAL PRIMARY KEY,
    document_id TEXT NOT NULL,
    version INT NOT NULL,
    chunk_idx INT NOT NULL,
    text TEXT NOT NULL,
    embedding vector(1024),
    UNIQUE (document_id, version, chunk_idx)
);

CREATE TABLE dialogs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE messages (
    id BIGSERIAL PRIMARY KEY,
    dialog_id TEXT REFERENCES dialogs(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    sources JSONB,
    tool_calls JSONB,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE requests (
    id TEXT PRIMARY KEY,
    dialog_id TEXT REFERENCES dialogs(id),
    idempotency_key TEXT UNIQUE,
    status TEXT NOT NULL,
    config_version TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    finished_at TIMESTAMPTZ,
    result JSONB
);

CREATE TABLE memory_facts (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    mem_key TEXT NOT NULL,
    value TEXT NOT NULL,
    version INT DEFAULT 1,
    deleted_at TIMESTAMPTZ,
    embedding vector(1024),
    UNIQUE (user_id, mem_key, version)
);
CREATE INDEX idx_memory_active ON memory_facts(user_id) WHERE deleted_at IS NULL;

CREATE TABLE proposals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    subject TEXT,
    description TEXT,
    priority TEXT,
    service_id TEXT,
    content_hash TEXT NOT NULL,
    superseded_by TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE tickets (
    idempotency_key TEXT PRIMARY KEY,
    ticket_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE traces (
    id TEXT PRIMARY KEY,
    request_id TEXT REFERENCES requests(id),
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);
