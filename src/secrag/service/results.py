"""Turn a finished agent run into the JSON the website already renders.

The step conversion below is the same logic as site/scripts/build_runs.py (which turns saved
benchmark runs into site/src/data/runs.json), so a live answer looks exactly like a recorded one.
One difference on purpose: the recorded runs are built offline and may stop on an unknown step;
a live request must never crash on one, so retry-search steps are mapped to their normal kind and
anything unknown is skipped.
"""

# Models billed at real money (the rest run on free tiers). Same set as scripts/run_benchmark.py.
PAID_MODELS = {"gemini-decision-1", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"}


def clean(text, limit: int | None = None) -> str:
    out = (text or "").replace("�", "'").replace("\n", " ").strip()
    return out if limit is None or len(out) <= limit else out[: limit - 1].rstrip() + "…"


def pnum(label: str) -> int:
    return int("".join(c for c in label if c.isdigit()) or 0)


def steps_from(trace: list[dict]) -> list[dict]:
    steps: list[dict] = []
    embed_ms = 0.0
    writes = 0
    for s in trace:
        node = s.get("node")
        ms = round(s.get("ms", 0))
        if node in ("rewrite", "retry_rewrite"):
            steps.append({"kind": "rewrite", "query": clean(s.get("query")), "company": s.get("company"),
                          "fiscalYear": s.get("fiscal_year"), "ms": ms})
        elif node in ("embed_query", "retry_embed_query"):
            embed_ms = s.get("ms", 0)
        elif node in ("rerank", "retry_rerank"):
            steps.append({"kind": "search", "pages": s.get("pages"), "ms": ms + round(embed_ms)})
        elif node == "gate":
            scores = sorted((s.get("new_scores") or {}).items(), key=lambda kv: pnum(kv[0]))
            steps.append({"kind": "gate", "round": s.get("round", 1),
                          "scores": [{"label": k, "p": round(v, 2)} for k, v in scores],
                          "dropped": s.get("dropped", []), "enough": round(s.get("enough", 0.0), 2), "ms": ms})
        elif node in ("writer", "writer_retry"):
            writes += 1
            steps.append({
                "kind": "write",
                "attempt": writes,
                "answer": clean(s.get("answer"), 400),
                "tools": [{"formula": t.get("formula"), "inputs": t.get("inputs"),
                           "value": round(t["value"], 2) if isinstance(t.get("value"), (int, float)) else None,
                           "unit": t.get("unit")} for t in (s.get("tools") or [])],
                "facts": [{"value": f.get("value"), "unit": f.get("unit"), "page": f.get("page"),
                           "quote": clean(f.get("quote"), 170)} for f in (s.get("facts") or [])][:6],
                "ms": ms,
            })
        elif node == "fact_check":
            probs = s.get("probs", {})
            contradiction = probs.get("contradiction")
            claims = [v for k, v in probs.items() if k != "contradiction"]
            steps.append({
                "kind": "check",
                "lowestSupport": round(min(claims), 2) if claims else None,
                "contradiction": round(contradiction, 2) if contradiction is not None else None,
                "failed": [clean(f, 230) for f in (s.get("failed") or [])],
                "ms": ms,
            })
        # anything else (e.g. "fallback") has no on-screen step; skipped on purpose
    return steps


def billed_cost(trace: list[dict]) -> float:
    return sum(e.get("cost", 0.0) for e in trace if e.get("model") in PAID_MODELS and not e.get("cached"))


def build_run(job_id: str, question: str, state: dict) -> dict:
    """state: the final agent state (as returned by agent.ask) -> the website's Run object."""
    trace = state.get("trace") or []
    answered = state.get("outcome") == "answered"
    g = state.get("gate")
    kept = [{"doc": p.hit.doc_name, "page": p.hit.page, "p": round(p.score if p.score is not None else 0.0, 2)}
            for p in (getattr(g, "kept", None) or [])]
    company = next((e.get("company") for e in trace if e.get("node") == "rewrite" and e.get("company")), None)
    total_cost = state.get("total_cost")
    if total_cost is None:
        total_cost = sum(e.get("cost", 0.0) for e in trace)
    total_ms = state.get("total_ms", sum(e.get("ms", 0.0) for e in trace))
    return {
        "id": job_id,
        "company": company or "",
        "question": clean(question),
        "outcome": state.get("outcome") or "abstained",
        "answer": clean(state.get("answer")),
        "reason": clean(state.get("reason"), 320) if not answered else None,
        "kept": kept,
        "verdict": None,          # live answers are not graded
        "verdictReason": None,
        "reference": "",          # no gold answer for a live question
        "listCost": round(total_cost, 5),
        "billed": round(billed_cost(trace), 5),
        "seconds": round(total_ms / 1000, 1),
        "steps": steps_from(trace),
    }


# ---- live progress steps (one per finished graph node) -------------------------------------------
def compact_step(node: str, update: dict | None) -> dict | None:
    """One short progress line for a node that just finished, or None if it did nothing visible.
    Returns {node, detail, ms, cost}; detail is plain English, no secrets."""
    events = (update or {}).get("trace") or []
    if not events:
        return None
    return {
        "node": node,
        "detail": _detail(node, events),
        "ms": round(sum(e.get("ms", 0.0) for e in events)),
        "cost": round(sum(e.get("cost", 0.0) for e in events), 6),
    }


def _find(events: list[dict], *names: str) -> dict:
    return next((e for e in events if e.get("node") in names), {})


def _detail(node: str, events: list[dict]) -> str:
    if node in ("retrieve", "retry_query"):
        q = clean(_find(events, "rewrite", "retry_rewrite").get("query"), 120)
        pages = _find(events, "rerank", "retry_rerank").get("pages")
        out = f'Searched the filings for "{q}"' if q else "Searched the filings"
        if node == "retry_query" and q:
            out = f'Tried a different search: "{q}"'
        if pages:
            out += f" and ranked {pages} candidate pages"
        return out
    if node == "gate":
        sent = sum(len(e.get("sent") or []) for e in events)
        dropped = sum(len(e.get("dropped") or []) for e in events)
        enough = events[-1].get("enough")
        out = f"Checked {sent} pages for evidence"
        if dropped:
            out += f", dropped {dropped} irrelevant"
        if enough is not None:
            out += f"; confidence the evidence is enough: {enough:.2f}"
        return out
    if node == "fallback":
        e = events[-1]
        return f"Read {len(e.get('pages') or [])} whole pages as a last resort; confidence {e.get('enough', 0.0):.2f}"
    if node == "write":
        used = len(events[-1].get("tools") or [])
        out = "Wrote an answer from the evidence"
        if used:
            out += f" and calculated {used} figure{'s' if used != 1 else ''}"
        return out
    if node == "fact_check":
        failed = events[-1].get("failed") or []
        if not failed:
            return "Fact check passed"
        return f"Fact check flagged {len(failed)} claim{'s' if len(failed) != 1 else ''}"
    return node
