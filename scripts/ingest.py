"""Step 2b: chunk the parsed pages, load them into Postgres, and embed them.

  uv run python scripts/ingest.py load            # chunk + insert (fast, local)
  uv run python scripts/ingest.py embed nim       # fill emb_nim  (NVIDIA NIM, free)
  uv run python scripts/ingest.py embed gemini    # fill emb_gemini (Gemini, paid)
  uv run python scripts/ingest.py index           # build HNSW indexes at the end

Every command is resumable: load skips existing chunks, embed only fills rows
whose column is still empty. Embedding is network-bound (the work happens on
NVIDIA's / Google's servers), so it barely touches the laptop's CPU.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.chunking import chunk_page  # noqa: E402
from secrag.db import DIMS, EMBED_COLUMNS, VECTOR_INDEXES, connect, init_schema  # noqa: E402
from secrag.embed import GeminiEmbedder, NimEmbedder  # noqa: E402
from secrag.factcheck import parsed_dir  # noqa: E402
from secrag.nim import ContentRejected  # noqa: E402

DATA = ROOT / "data"
EMBEDDERS = {
    "nim": lambda: NimEmbedder("nvidia/nemotron-3.5-embed-8b", dims=DIMS),
    "gemini": lambda: GeminiEmbedder("gemini-embedding-001", dims=DIMS),
}
BATCH = {"nim": 32, "gemini": 64}
THREADS = {"nim": 4, "gemini": 4}


def load_doc_info() -> dict[str, dict]:
    rows = [json.loads(l) for l in (DATA / "raw" / "financebench_document_information.jsonl").open(encoding="utf-8")]
    return {r["doc_name"]: r for r in rows}


def cmd_load() -> None:
    conn = connect()
    init_schema(conn)
    info = load_doc_info()
    done = {r[0] for r in conn.execute("SELECT DISTINCT doc_name FROM chunks")}
    files = sorted(parsed_dir().glob("*.jsonl"))   # SECRAG_PARSED_DIR picks the parse (v3: parsed_nemo)
    print(f"reading {parsed_dir()} into {conn.info.dbname}", flush=True)
    total = 0
    for f in files:
        if f.stem in done:
            continue
        meta = info[f.stem]
        rows = []
        for line in f.open(encoding="utf-8"):
            p = json.loads(line)
            for c in chunk_page(p["doc_name"], p["page"], p["text"], meta["company"], meta["doc_type"], meta["doc_period"]):
                rows.append((c.doc_name, meta["company"], meta["doc_type"], int(meta["doc_period"]),
                             c.page, c.chunk_idx, c.header, c.text.replace("\x00", "")))
        with conn.cursor() as cur, conn.transaction():
            cur.executemany(
                "INSERT INTO chunks (doc_name, company, doc_type, doc_period, page, chunk_idx, header, text) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", rows)
        total += len(rows)
        print(f"  {f.stem}: {len(rows)} chunks", flush=True)
    n = conn.execute("SELECT count(*), count(DISTINCT doc_name) FROM chunks").fetchone()
    print(f"loaded {total} new chunks; table now has {n[0]} chunks from {n[1]} filings")


def cmd_embed(which: str) -> None:
    col = EMBED_COLUMNS[which]
    embedder = EMBEDDERS[which]()
    conn = connect()
    todo = conn.execute(f"SELECT id, header || E'\\n\\n' || text FROM chunks WHERE {col} IS NULL ORDER BY id").fetchall()
    print(f"{len(todo)} chunks to embed with {which}", flush=True)
    batches = [todo[i:i + BATCH[which]] for i in range(0, len(todo), BATCH[which])]
    start, done, tokens = time.time(), 0, 0

    skipped: list[int] = []

    def embed_safely(batch):
        """If NIM's safety filter rejects a batch, split it to find the flagged chunk(s)."""
        try:
            res = embedder.embed([t for _, t in batch], input_type="passage")
            return list(batch), res.vectors, res.tokens
        except ContentRejected:
            if len(batch) == 1:
                skipped.append(batch[0][0])
                return [], [], 0
            mid = len(batch) // 2
            a_rows, a_vecs, a_tok = embed_safely(batch[:mid])
            b_rows, b_vecs, b_tok = embed_safely(batch[mid:])
            return a_rows + b_rows, a_vecs + b_vecs, a_tok + b_tok

    def work(batch):
        rows, vecs, tok = embed_safely(batch)
        return batch, rows, vecs, tok

    with ThreadPoolExecutor(THREADS[which]) as pool, connect() as wconn:
        for batch, rows, vecs, tok in pool.map(work, batches):
            if rows:
                with wconn.cursor() as cur, wconn.transaction():
                    cur.executemany(f"UPDATE chunks SET {col} = %s WHERE id = %s",
                                    [(vec, cid) for (cid, _), vec in zip(rows, vecs)])
            done += len(batch)
            tokens += tok
            rate = done / max(time.time() - start, 1e-9)
            print(f"\r  {done}/{len(todo)}  {tokens:,} tokens  ~{(len(todo) - done) / rate / 60:.0f} min left   ",
                  end="", flush=True)
    print(f"\ndone: {done} chunks, {tokens:,} tokens, {(time.time() - start) / 60:.1f} min")
    if skipped:
        log = DATA / f"embed_skipped_{which}.txt"
        with log.open("a", encoding="utf-8") as f:
            f.writelines(f"{cid}\n" for cid in skipped)
        print(f"{len(skipped)} chunks rejected by the provider's safety filter; ids in {log.name}")


def cmd_index() -> None:
    conn = connect()
    for sql in VECTOR_INDEXES:
        t = time.time()
        conn.execute(sql)
        print(f"  {sql.split()[5]} built in {time.time() - t:.0f}s")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "load":
        cmd_load()
    elif cmd == "embed" and len(sys.argv) > 2 and sys.argv[2] in EMBEDDERS:
        cmd_embed(sys.argv[2])
    elif cmd == "index":
        cmd_index()
    else:
        print(__doc__)
