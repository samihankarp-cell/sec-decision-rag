"""Turn saved agent runs into the chat demo's data (src/data/runs.json).

  python scripts/build_runs.py            # uses the run the site's numbers come from (dev_v1)
  python scripts/build_runs.py dev_v3     # switch the demo to another saved run

Reads data/results/runs/D4/<run>/<question id>.json from the project. Nothing is invented:
every probability, query, quote and answer is copied from the saved trace. An unknown step type
stops the script instead of being silently dropped.
"""

import json
import sys
from pathlib import Path

RUN = sys.argv[1] if len(sys.argv) > 1 else "dev_v1"
# Chosen to show the real mix: correct answers (one with the calculator), an abstention the
# fact check forced, and a wrong answer. Order is the order of the suggested questions.
IDS = ["00757", "00215", "00563", "00407", "00822", "00283"]

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "data" / "results" / "runs" / "D4" / RUN
OUT = Path(__file__).resolve().parents[1] / "src" / "data" / "runs.json"


def clean(text: str | None, limit: int | None = None) -> str:
    out = (text or "").replace("�", "'").replace("\n", " ").strip()
    return out if limit is None or len(out) <= limit else out[: limit - 1].rstrip() + "…"


def pnum(label: str) -> int:
    return int("".join(c for c in label if c.isdigit()) or 0)


def steps_from(trace: list[dict]) -> list[dict]:
    steps: list[dict] = []
    embed_ms = 0.0
    writes = 0
    for s in trace:
        node = s["node"]
        ms = round(s.get("ms", 0))
        if node == "rewrite":
            steps.append({"kind": "rewrite", "query": clean(s.get("query")), "company": s.get("company"), "fiscalYear": s.get("fiscal_year"), "ms": ms})
        elif node == "embed_query":
            embed_ms = s.get("ms", 0)
        elif node == "rerank":
            steps.append({"kind": "search", "pages": s.get("pages"), "ms": ms + round(embed_ms)})
        elif node == "gate":
            scores = sorted(s["new_scores"].items(), key=lambda kv: pnum(kv[0]))
            steps.append({"kind": "gate", "round": s["round"], "scores": [{"label": k, "p": round(v, 2)} for k, v in scores], "dropped": s.get("dropped", []), "enough": round(s["enough"], 2), "ms": ms})
        elif node in ("writer", "writer_retry"):
            writes += 1
            steps.append({
                "kind": "write",
                "attempt": writes,
                "answer": clean(s.get("answer"), 400),
                "tools": [{"formula": t.get("formula"), "inputs": t.get("inputs"), "value": round(t["value"], 2) if isinstance(t.get("value"), (int, float)) else None, "unit": t.get("unit")} for t in (s.get("tools") or [])],
                "facts": [{"value": f.get("value"), "unit": f.get("unit"), "page": f.get("page"), "quote": clean(f.get("quote"), 170)} for f in (s.get("facts") or [])][:6],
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
        else:
            raise SystemExit(f"Unknown step type {node!r}. Add it here on purpose rather than dropping it.")
    return steps


def build(question_id: str) -> dict:
    d = json.loads((SRC / f"financebench_id_{question_id}.json").read_text(encoding="utf-8"))
    grade = (d.get("grades") or {}).get("ultra", {})
    answered = d["outcome"] == "answered"
    return {
        "id": d["id"],
        "company": d["company"],
        "question": clean(d["question"]),
        "outcome": d["outcome"],
        "answer": clean(d.get("answer")),
        "reason": clean(d.get("reason"), 320) if not answered else None,
        "kept": [{"doc": p["doc"], "page": p["page"], "p": round(p["score"], 2)} for p in d.get("kept_pages", [])],
        "verdict": grade.get("verdict"),
        "verdictReason": clean(grade.get("reason"), 240) if grade.get("verdict") == "incorrect" else None,
        "reference": clean(d.get("gold_answer"), 280),
        "listCost": round(d["total_cost"], 5),
        "billed": round(d["billed_cost"], 5),
        "seconds": round(d["total_ms"] / 1000, 1),
        "steps": steps_from(d["trace"]),
    }


runs = [build(i) for i in IDS]
OUT.write_text(json.dumps({"run": RUN, "runs": runs}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"wrote {OUT.name}: {len(runs)} runs from {RUN}")
for r in runs:
    print(" ", r["id"][-5:], r["outcome"], r["verdict"], f'{len(r["steps"])} steps', f'{r["seconds"]}s')
