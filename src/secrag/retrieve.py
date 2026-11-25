"""Step 3: query rewriter + hybrid retriever.

rewrite():  Nemotron Lightning (reasoning off) turns the question into a search
            query and picks the company from the corpus's own list.
            (Term: query rewriting, metadata filter extraction.)
retrieve(): meaning search (pgvector) + keyword search (Postgres full-text),
            merged with Reciprocal Rank Fusion. (Term: hybrid retrieval, RRF.)
"""
import json
import re
import time
from dataclasses import dataclass, field

from secrag import nim
from secrag.db import EMBED_COLUMNS
from secrag.embed import GeminiEmbedder, NimEmbedder

REWRITER_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
RRF_K = 60

REWRITE_PROMPT = """You turn a question about a company's SEC filing into a search query.

Companies in the collection:
{companies}

Return only JSON, no other text:
{{"query": "<short keyword-rich search query; no facts or numbers you were not given>",
  "company": "<exact name from the list above ONLY if the question names that company or an obvious nickname of it (e.g. JnJ); otherwise null. Never guess.>",
  "fiscal_year": <the fiscal year the question is about, as an integer, or null>}}

Question: {question}"""


@dataclass
class Rewrite:
    query: str
    company: str | None
    fiscal_year: int | None
    tokens_in: int = 0
    tokens_out: int = 0
    ms: float = 0.0


@dataclass
class Hit:
    id: int
    doc_name: str
    company: str
    doc_period: int
    page: int
    header: str
    text: str
    score: float
    ranks: dict = field(default_factory=dict)  # {"vector": 3, "keyword": 12}


def rewrite(question: str, companies: list[str]) -> Rewrite:
    t = time.perf_counter()
    d = nim.post("/chat/completions", {
        "model": REWRITER_MODEL,
        "messages": [{"role": "user", "content": REWRITE_PROMPT.format(
            companies="\n".join(f"- {c}" for c in companies), question=question)}],
        "max_tokens": 200,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},  # no hidden reasoning tokens
    })
    ms = (time.perf_counter() - t) * 1000
    usage = d.get("usage") or {}
    raw = d["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        obj = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        obj = {}
    company = obj.get("company")
    if company not in companies:  # never trust a name that isn't in the corpus
        company = None
    year = obj.get("fiscal_year")
    year = int(year) if isinstance(year, (int, float)) or (isinstance(year, str) and year.isdigit()) else None
    return Rewrite(obj.get("query") or question, company, year,
                   usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), ms)


class Retriever:
    def __init__(self, conn, embedder_name: str = "nim"):
        from secrag.db import DIMS

        self.conn = conn
        self.col = EMBED_COLUMNS[embedder_name]
        self.embedder = (NimEmbedder("nvidia/nemotron-3.5-embed-8b", dims=DIMS) if embedder_name == "nim"
                         else GeminiEmbedder("gemini-embedding-001", dims=DIMS))
        self.companies = [r[0] for r in conn.execute("SELECT DISTINCT company FROM chunks ORDER BY 1")]
        conn.execute("SET hnsw.ef_search = 200")
        self._qcache: dict[str, list[float]] = {}

    def _filters(self, company, doc_name):
        where, args = [], []
        if doc_name:  # oracle mode: restrict to the gold filing
            where.append("doc_name = %s")
            args.append(doc_name)
        elif company:
            where.append("company = %s")
            args.append(company)
        return (" AND " + " AND ".join(where)) if where else "", args

    def search(self, query: str, company: str | None = None, doc_name: str | None = None,
               k_each: int = 100, k: int = 50) -> list[Hit]:
        flt, fargs = self._filters(company, doc_name)
        if query not in self._qcache:  # the same query is searched in several modes
            self._qcache[query] = self.embedder.embed([query], input_type="query").vectors[0]
        qvec = self._qcache[query]
        cols = "id, doc_name, company, doc_period, page, header, text"

        vec_rows = self.conn.execute(
            f"SELECT {cols} FROM chunks WHERE {self.col} IS NOT NULL{flt} "
            f"ORDER BY {self.col} <=> %s::vector LIMIT %s", [*fargs, qvec, k_each]).fetchall()

        # OR-ed keywords, ranked by cover density; AND would miss most paraphrases
        kw_rows = self.conn.execute(
            f"WITH q AS (SELECT to_tsquery('english', replace(plainto_tsquery('english', %s)::text, '&', '|')) AS q) "
            f"SELECT {cols} FROM chunks, q WHERE tsv @@ q.q{flt} "
            f"ORDER BY ts_rank_cd(tsv, q.q) DESC LIMIT %s", [query, *fargs, k_each]).fetchall()

        fused: dict[int, Hit] = {}
        for name, rows in (("vector", vec_rows), ("keyword", kw_rows)):
            for rank, r in enumerate(rows, 1):
                h = fused.get(r[0]) or Hit(*r, score=0.0)
                h.score += 1.0 / (RRF_K + rank)
                h.ranks[name] = rank
                fused[r[0]] = h
        return sorted(fused.values(), key=lambda h: h.score, reverse=True)[:k]
