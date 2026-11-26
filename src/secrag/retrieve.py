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

# v2: finance-aware. The output format lives in the JSON schema (structured
# output), so the prompt only explains HOW to rewrite.
REWRITE_PROMPT_V2 = """You write search queries that find the right page in a company's SEC filings
(10-K, 10-Q, 8-K, earnings releases). The search matches both meaning and exact words,
so use the words the filing itself would print.

How to write "query":
1. Translate finance shorthand into the line items a filing uses, and keep the original term too.
   e.g. capex -> purchases of property, plant and equipment; revenue -> net sales, total revenues;
   EBITDA -> operating income, depreciation and amortization.
2. If the question needs a ratio or calculation, name the line items it is built from
   (e.g. quick ratio -> cash, marketable securities, accounts receivable, total current liabilities).
3. If the question itself names a financial statement (cash flow statement, balance sheet,
   income statement), include it. Do not add a statement, document type or section it doesn't name.
4. Keep period words exactly as written (FY2022, fiscal 2022, Q2 2023). Never add a year or period
   the question doesn't state.
5. Drop instructions that don't help search (round to two decimals, answer in USD millions, explain why).
6. Never add facts, numbers or companies that are not in the question. Keep the question's own key
   words. 8 to 25 words.

"company": the company from the list ONLY if the question names it or an obvious nickname (JnJ);
otherwise null. Never guess.
"fiscal_year": the fiscal year the question is about, or null.

Companies in the collection: {companies}

Question: {question}"""


YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def strip_invented_years(query: str, question: str) -> str:
    """Small models sometimes add a year the question never mentions (we saw
    "2023 proxy statement" for a 2022 filing). Code enforces what the prompt asks."""
    allowed = set(YEAR_RE.findall(question))
    cleaned = YEAR_RE.sub(lambda m: m.group(0) if m.group(0) in allowed else "", query)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def fuse(*ranked_lists: list["Hit"], k: int = 50) -> list["Hit"]:
    """Reciprocal Rank Fusion across several result lists (multi-query / RAG-Fusion)."""
    fused: dict[int, Hit] = {}
    for hits in ranked_lists:
        for rank, h in enumerate(hits, 1):
            if h.id not in fused:
                fused[h.id] = Hit(h.id, h.doc_name, h.company, h.doc_period, h.page, h.header, h.text, 0.0, {})
            fused[h.id].score += 1.0 / (RRF_K + rank)
    return sorted(fused.values(), key=lambda h: h.score, reverse=True)[:k]


def rewrite_schema(companies: list[str]) -> dict:
    """Structured output: the reply must match this, and company can only be a
    real name from the corpus (or null). No regex parsing, no invented names."""
    return {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "company": {"type": ["string", "null"], "enum": [*companies, None]},
            "fiscal_year": {"type": ["integer", "null"]},
        },
        "required": ["query", "company", "fiscal_year"],
        "additionalProperties": False,
    }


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


def rewrite(question: str, companies: list[str], prompt: str = "v1", structured: bool = False,
            model: str = REWRITER_MODEL) -> Rewrite:
    if prompt == "v2":
        content = REWRITE_PROMPT_V2.format(companies=", ".join(companies), question=question)
    elif prompt.startswith("s"):  # sandbox variants (secrag.rewrite_variants)
        from secrag.rewrite_variants import VARIANTS
        content = VARIANTS[prompt].format(companies=", ".join(companies), question=question)
    else:
        content = REWRITE_PROMPT.format(companies="\n".join(f"- {c}" for c in companies), question=question)
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": 200,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},  # no hidden reasoning tokens
    }
    if structured:
        payload["response_format"] = {"type": "json_schema", "json_schema": {
            "name": "rewrite", "schema": rewrite_schema(companies), "strict": True}}
    t = time.perf_counter()
    d = nim.post("/chat/completions", payload)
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


RERANK_URL = "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
RERANK_MODEL = "nvidia/nemotron-3.5-rerank-8b"


@dataclass
class RerankResult:
    hits: list
    tokens: int = 0
    ms: float = 0.0
    rejected: int = 0  # passages NIM's safety filter refused to score


def rerank(question: str, hits: list["Hit"]) -> RerankResult:
    """Classic reranker (a cross-encoder): reads the question next to each
    passage and scores how well that passage answers it, then re-sorts.
    It gets the user's original question, not the search query, because it
    reads full sentences. (Term: cross-encoder reranking.)"""
    if not hits:
        return RerankResult([])
    t = time.perf_counter()
    logits: dict[int, float] = {}
    tokens = 0
    rejected: list[int] = []

    def score(idx: list[int]) -> None:
        """NIM's safety filter rejects a whole batch if one passage trips it.
        Split until the flagged passage is isolated; it then sinks to the bottom.
        Cross-encoder scores are per (question, passage) pair, so scores from
        separate calls are directly comparable."""
        nonlocal tokens
        try:
            d = nim.post(RERANK_URL, {
                "model": RERANK_MODEL,
                "query": {"text": question},
                "passages": [{"text": f"{hits[i].header}\n\n{hits[i].text}"} for i in idx],
                "truncate": "END",
            }, timeout=120)
        except nim.ContentRejected:
            if len(idx) == 1:
                rejected.append(idx[0])
                return
            score(idx[: len(idx) // 2])
            score(idx[len(idx) // 2:])
            return
        tokens += (d.get("usage") or {}).get("prompt_tokens", 0)
        for r in d["rankings"]:
            logits[idx[r["index"]]] = r["logit"]

    score(list(range(len(hits))))
    ms = (time.perf_counter() - t) * 1000
    order = sorted(range(len(hits)), key=lambda i: logits.get(i, float("-inf")), reverse=True)
    out = []
    for i in order:
        h = hits[i]
        h.ranks["rerank_logit"] = logits.get(i)
        out.append(h)
    return RerankResult(out, tokens, ms, len(rejected))


def rerank_parallel(question: str, hits: list["Hit"], shard_size: int = 50) -> RerankResult:
    """Rerank a big pile (e.g. 100) in shards that run AT THE SAME TIME.

    Algorithm:
      1. Split the pile into shards of `shard_size` (100 -> two shards of 50).
      2. Send every shard to the reranker concurrently (asyncio fan-out). Most
         of a call is waiting on NVIDIA's server, so 2 calls in parallel take
         about as long as 1.
      3. Merge: the reranker scores each (question, page) pair on its own
         (pointwise), so scores from different shards are on the same scale.
         Just sort everything by score. No second reranking pass is needed.
    Pages the safety filter refused have no score and sink to the bottom.
    (Terms: async fan-out, sharding, pointwise scoring, merge by score.)
    """
    import asyncio

    shards = [hits[i:i + shard_size] for i in range(0, len(hits), shard_size)]
    if not shards:
        return RerankResult([])

    async def fan_out():
        return await asyncio.gather(*(asyncio.to_thread(rerank, question, s) for s in shards))

    t = time.perf_counter()
    results = asyncio.run(fan_out())
    ms = (time.perf_counter() - t) * 1000

    merged = [h for r in results for h in r.hits]
    merged.sort(key=lambda h: h.ranks.get("rerank_logit") if h.ranks.get("rerank_logit") is not None
                else float("-inf"), reverse=True)
    return RerankResult(merged, sum(r.tokens for r in results), ms, sum(r.rejected for r in results))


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
        self.embed_tokens = 0  # query-embedding tokens, priced at list price in the trace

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
               k_each: int = 100, k: int = 50, year: int | None = None,
               year_boost: float = 0.0) -> list[Hit]:
        """year_boost: extra score for chunks from filings of `year` (a soft
        preference, not a filter: a FY2023 10-K also reports FY2022 numbers)."""
        flt, fargs = self._filters(company, doc_name)
        if query not in self._qcache:  # the same query is searched in several modes
            res = self.embedder.embed([query], input_type="query")
            self.embed_tokens += res.tokens
            self._qcache[query] = res.vectors[0]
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
        if year and year_boost:
            for h in fused.values():
                if h.doc_period == year:
                    h.score += year_boost
        return sorted(fused.values(), key=lambda h: h.score, reverse=True)[:k]


# ---------------------------------------------------------------------------
# The locked retrieval pipeline (decided 2026-11-24 on the dev split).
# Everything the agent uses goes through this one function, so the setup
# can't drift between experiments.
# ---------------------------------------------------------------------------
PIPELINE = {
    "rewriter_model": REWRITER_MODEL,  # small Nemotron Lightning; Super tied at ~15x the latency
    "prompt": "v2",                    # finance-aware rewrite instructions
    "structured": True,                # JSON schema; company is an enum of real names
    "year_guard": True,                # strip years the question never mentioned
    "year_boost": 0.01,                # soft preference for the question's fiscal year
    "fuse_original": True,             # also search the raw question, merge with RRF
    "company_filter": False,           # hurts once a reranker sorts the list
    "pool": 50,                        # top 100 rescued nothing at 2x the tokens
    "rerank": True,                    # nemotron-3.5-rerank-8b, one call
}


@dataclass
class RetrievalResult:
    hits: list
    rewrite: Rewrite
    rerank_tokens: int = 0
    rerank_ms: float = 0.0
    rerank_rejected: int = 0
    total_ms: float = 0.0


def run_retrieval(retriever: "Retriever", question: str, cfg: dict = PIPELINE) -> RetrievalResult:
    """rewrite -> hybrid search (rewritten + original, merged) -> rerank."""
    t = time.perf_counter()
    rw = rewrite(question, retriever.companies, prompt=cfg["prompt"],
                 structured=cfg["structured"], model=cfg["rewriter_model"])
    if cfg["year_guard"]:
        rw.query = strip_invented_years(rw.query, question)
    kw = dict(company=rw.company if cfg["company_filter"] else None,
              year=rw.fiscal_year, year_boost=cfg["year_boost"],
              k=cfg["pool"], k_each=max(100, cfg["pool"]))
    hits = retriever.search(rw.query, **kw)
    if cfg["fuse_original"]:
        hits = fuse(hits, retriever.search(question, **kw), k=cfg["pool"])
    result = RetrievalResult(hits, rw)
    if cfg["rerank"]:
        rr = rerank_parallel(question, hits) if len(hits) > 50 else rerank(question, hits)
        result.hits, result.rerank_tokens, result.rerank_ms, result.rerank_rejected = (
            rr.hits, rr.tokens, rr.ms, rr.rejected)
    result.total_ms = (time.perf_counter() - t) * 1000
    return result
