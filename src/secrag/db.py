"""Postgres + pgvector: one table of chunks, two embedding columns.

Both embedding models are stored side by side so Step 3 can compare them on
exactly the same chunks. Both use 1536 dimensions (NIM via Matryoshka
truncation), which keeps the comparison fair and fits an HNSW index.
"""
import os

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

load_dotenv()

DIMS = 1536
EMBED_COLUMNS = {"nim": "emb_nim", "gemini": "emb_gemini"}

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks (
    id          bigserial PRIMARY KEY,
    doc_name    text NOT NULL,
    company     text NOT NULL,
    doc_type    text NOT NULL,
    doc_period  int  NOT NULL,
    page        int  NOT NULL,       -- 0-based, matches FinanceBench
    chunk_idx   int  NOT NULL,
    header      text NOT NULL,
    text        text NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS
                  (to_tsvector('english', header || ' ' || text)) STORED,
    emb_nim     vector({DIMS}),
    emb_gemini  vector({DIMS}),
    UNIQUE (doc_name, page, chunk_idx)
);
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_doc_idx ON chunks (company, doc_period);
"""

VECTOR_INDEXES = [
    f"CREATE INDEX IF NOT EXISTS chunks_{col}_hnsw ON chunks USING hnsw ({col} vector_cosine_ops)"
    for col in EMBED_COLUMNS.values()
]


def connect() -> psycopg.Connection:
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def init_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
