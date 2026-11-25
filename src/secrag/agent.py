"""Step 4: the agent graph (LangGraph), D4 shape: the reranker orders the
pages, Decisions makes the yes/no calls.

  retrieve -> gate --enough--> write -> fact_check --pass--> answer
                |                 ^          |
                |                 |          +--fail, once--> write (with feedback)
                |                 |          +--fail again--> abstain
                +--not enough (after rank 20)--> retry_query (once) -> gate
                +--still not enough--> fallback (whole pages + images)
                                         --enough--> write   --no--> abstain

Every model call appends to the trace: node, model, tokens in/out, cost at
list price, time. (Terms: stateful graph, conditional edges, Corrective RAG,
Self-RAG, abstention.)
"""
import operator
import time
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, StateGraph

from secrag import factcheck, gate, prices, retrieve, writer

EMBED_MODEL = "nvidia/nemotron-3.5-embed-8b"
RETRY_LABEL_OFFSET = 50   # retry pages are P51.., so labels never clash


class State(TypedDict, total=False):
    question: str
    hits: list
    seen_ids: set
    query: str
    gate: Any
    query_retries: int
    writer_pages: dict
    written: Any
    fact: Any
    fact_retries: int
    feedback: str | None
    outcome: str           # "answered" | "abstained"
    answer: str
    reason: str
    trace: Annotated[list, operator.add]


def _event(node: str, model: str | None = None, tokens_in: int = 0, tokens_out: int = 0,
           cost: float | None = None, ms: float = 0.0, **detail) -> dict:
    if cost is None:
        cost = prices.cost(model, tokens_in, tokens_out) if model else 0.0
    return {"node": node, "model": model, "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cost": cost, "ms": ms, **detail}


def _memo(cache: dict | None, key: tuple, fn):
    """Run fn once per key. On replay, return the same update with its trace
    events marked cached=True, so a second writer sees the exact same pages
    and the run's real (billed) spend isn't counted twice."""
    if cache is None:
        return fn()
    if key not in cache:
        cache[key] = fn()
        return cache[key]
    out = dict(cache[key])
    out["trace"] = [{**e, "cached": True} for e in out.get("trace", [])]
    return out


def build_graph(retriever: "retrieve.Retriever", writer_model: str = writer.WRITER_MODEL,
                cache: dict | None = None):
    """cache: share one dict between graphs to give several writers identical
    retrieval, gate and fallback results (a fair writer comparison)."""
    def _retrieve(s: State) -> dict:
        t0 = retriever.embed_tokens
        r = retrieve.run_retrieval(retriever, s["question"])
        rw = r.rewrite
        return {"hits": r.hits, "seen_ids": {h.id for h in r.hits}, "query": rw.query, "query_retries": 0,
                "fact_retries": 0, "feedback": None, "trace": [
                    _event("rewrite", retrieve.REWRITER_MODEL, rw.tokens_in, rw.tokens_out, ms=rw.ms,
                           query=rw.query, company=rw.company, fiscal_year=rw.fiscal_year),
                    _event("embed_query", EMBED_MODEL, retriever.embed_tokens - t0),
                    _event("rerank", retrieve.RERANK_MODEL, r.rerank_tokens, ms=r.rerank_ms,
                           pages=len(r.hits), rejected=r.rerank_rejected)]}

    def _gate(s: State) -> dict:
        retry = bool(s.get("query_retries"))
        offset = RETRY_LABEL_OFFSET if retry else 0
        carried = s["gate"].kept if retry and s.get("gate") else None   # keep what pass 1 found
        g = gate.run_gate(s["question"], s["hits"], label_offset=offset, carried=carried)
        events = [_event("gate", "gemini-decision-1", rd.input_tokens, cost=rd.cost, ms=rd.ms,
                         round=rd.round, sent=rd.sent, new_scores=rd.new_scores,
                         dropped=rd.dropped, enough=rd.enough) for rd in g.rounds]
        pages = {p.label: p.block() for p in gate.writer_pages(g.kept)}
        return {"gate": g, "writer_pages": pages, "trace": events}

    def after_gate(s: State) -> str:
        if s["gate"].enough:
            return "write"
        return "retry_query" if not s.get("query_retries") else "fallback"

    def _retry_query(s: State) -> dict:
        """One new search, with the reason the first one failed. Only pages
        not seen before go to the gate."""
        hint = (f"{s['question']}\n\n(The search query \"{s['query']}\" did not find enough evidence. "
                "Write a different query: other line-item names, the statement or section that would hold it.)")
        rw = retrieve.rewrite(hint, retriever.companies, prompt="v2", structured=True)
        rw.query = retrieve.strip_invented_years(rw.query, s["question"])
        t0 = retriever.embed_tokens
        hits = [h for h in retriever.search(rw.query, k=50, k_each=100, year=rw.fiscal_year, year_boost=0.01)
                if h.id not in s["seen_ids"]]
        rr = retrieve.rerank(s["question"], hits)
        return {"hits": rr.hits, "seen_ids": s["seen_ids"] | {h.id for h in rr.hits}, "query": rw.query,
                "query_retries": 1, "trace": [
                    _event("retry_rewrite", retrieve.REWRITER_MODEL, rw.tokens_in, rw.tokens_out, ms=rw.ms,
                           query=rw.query),
                    _event("retry_embed_query", EMBED_MODEL, retriever.embed_tokens - t0),
                    _event("retry_rerank", retrieve.RERANK_MODEL, rr.tokens, ms=rr.ms, pages=len(rr.hits))]}

    def _fallback(s: State) -> dict:
        kept = [p.hit for p in gate.writer_pages(s["gate"].kept)]
        fb = factcheck.page_fallback(s["question"], kept + [h for h in s["hits"] if h not in kept])
        ev = _event("fallback", "gemini-decision-1", fb.input_tokens, cost=fb.cost, ms=fb.ms,
                    enough=fb.prob, pages=list(fb.pages))
        if fb.enough:
            return {"writer_pages": fb.pages, "trace": [ev]}
        return {"outcome": "abstained", "reason": f"not enough evidence after all searches (best {fb.prob:.2f})",
                "trace": [ev]}

    def retrieve_node(s): return _memo(cache, ("retrieve", s["question"]), lambda: _retrieve(s))
    def gate_node(s): return _memo(cache, ("gate", s["question"], s.get("query_retries", 0)), lambda: _gate(s))
    def retry_query_node(s): return _memo(cache, ("retry", s["question"]), lambda: _retry_query(s))
    def fallback_node(s): return _memo(cache, ("fallback", s["question"]), lambda: _fallback(s))

    def after_fallback(s: State) -> str:
        return "abstain" if s.get("outcome") == "abstained" else "write"

    def write_node(s: State) -> dict:
        w = writer.write(s["question"], s["writer_pages"], s.get("feedback"), model=writer_model)
        events = [_event(c["node"], c["model"], c["tokens_in"], c["tokens_out"], cost=c["cost"], ms=c["ms"],
                         checks=c.get("checks"), answer=c.get("answer"), finish_reason=c.get("finish_reason"),
                         raw_text=c.get("raw_text"))
                  for c in w.calls]
        events[-1].update(tools=[{"tool": r.tool, "inputs": r.inputs, "formula": r.formula,
                                  "value": r.value, "unit": r.unit} for r in w.tool_results],
                          facts=w.raw.get("facts"))
        out = {"written": w, "trace": events}
        if not w.ok:
            why = "; ".join(w.checks) if w.checks else w.answer
            out.update(outcome="abstained", reason=f"writer could not give a checked answer: {why}")
        return out

    def after_write(s: State) -> str:
        return "abstain" if s.get("outcome") == "abstained" else "fact_check"

    def fact_check_node(s: State) -> dict:
        w = s["written"]
        fc = factcheck.fact_check(s["question"], w.answer, w.raw, s["writer_pages"])
        ev = _event("fact_check", "gemini-decision-1", fc.input_tokens, cost=fc.cost, ms=fc.ms,
                    probs=fc.probs, failed=fc.failed)
        if fc.passed:
            return {"fact": fc, "outcome": "answered", "answer": w.answer, "trace": [ev]}
        if not s.get("fact_retries"):
            return {"fact": fc, "fact_retries": 1, "feedback": factcheck.feedback_for_writer(fc), "trace": [ev]}
        return {"fact": fc, "outcome": "abstained", "reason": "fact check failed twice: " + "; ".join(fc.failed),
                "trace": [ev]}

    def after_fact(s: State) -> str:
        if s.get("outcome") == "answered":
            return "answer"
        return "abstain" if s.get("outcome") == "abstained" else "write"

    def answer_node(s: State) -> dict:
        return {}

    def abstain_node(s: State) -> dict:
        """Show only figures that passed the checks, never the rejected sentence."""
        w, fc = s.get("written"), s.get("fact")
        if not w:
            return {"answer": writer.ABSTAIN_BASE}
        return {"answer": writer.abstain_message(w, fc.probs if fc else None, factcheck.FACT_THRESHOLD)}

    g = StateGraph(State)
    for name, fn in [("retrieve", retrieve_node), ("gate", gate_node), ("retry_query", retry_query_node),
                     ("fallback", fallback_node), ("write", write_node), ("fact_check", fact_check_node),
                     ("answer", answer_node), ("abstain", abstain_node)]:
        g.add_node(name, fn)
    g.set_entry_point("retrieve")
    g.add_edge("retrieve", "gate")
    g.add_conditional_edges("gate", after_gate, ["write", "retry_query", "fallback"])
    g.add_edge("retry_query", "gate")
    g.add_conditional_edges("fallback", after_fallback, ["write", "abstain"])
    g.add_conditional_edges("write", after_write, ["fact_check", "abstain"])
    g.add_conditional_edges("fact_check", after_fact, ["answer", "write", "abstain"])
    g.add_edge("answer", END)
    g.add_edge("abstain", END)
    return g.compile()


def ask(graph, question: str) -> dict:
    """Run one question; returns the final state plus totals."""
    t = time.perf_counter()
    s = graph.invoke({"question": question, "trace": []})
    s["total_ms"] = (time.perf_counter() - t) * 1000
    s["total_cost"] = sum(e["cost"] for e in s["trace"])                       # list price, whole pipeline
    s["new_cost"] = sum(e["cost"] for e in s["trace"] if not e.get("cached"))  # spent in this run
    return s
