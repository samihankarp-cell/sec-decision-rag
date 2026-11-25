"""Step 4 checkpoint: run the agent on a few DEV questions and save full traces.

Paid calls: Decisions (gate rounds, fact check, maybe fallback). NIM calls are
counted at list price in the trace but not charged. The test split is never
touched here.

  uv run python scripts/run_agent.py --n 8 --writers super

With several writers, retrieval, the gate and the fallback run ONCE per
question and are shared, so every writer reads exactly the same pages.
"""
import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag import db  # noqa: E402
from secrag.agent import ask, build_graph  # noqa: E402
from secrag.retrieve import Retriever  # noqa: E402
from secrag.writer import WRITERS  # noqa: E402

OUT = ROOT / "data" / "results" / "traces_dev"


def to_json(state: dict, row: dict) -> dict:
    g = state.get("gate")
    return {
        "id": row["financebench_id"], "question": row["question"], "gold_answer": row["answer"],
        "gold_pages": [(e["doc_name"], e["evidence_page_num"]) for e in row.get("evidence", [])],
        "outcome": state.get("outcome"), "answer": state.get("answer"), "reason": state.get("reason"),
        "kept_pages": [{"label": p.label, "doc": p.hit.doc_name, "page": p.hit.page, "score": p.score}
                       for p in (g.kept if g else [])],
        "total_cost": state["total_cost"], "new_cost": state["new_cost"], "total_ms": state["total_ms"],
        "trace": state["trace"],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--writers", default="super")
    ap.add_argument("--ids", default="", help="comma-separated dev question ids; overrides --n/--seed")
    args = ap.parse_args()
    writers = args.writers.split(",")

    rows = [json.loads(l) for l in (ROOT / "data" / "splits" / "dev.jsonl").open(encoding="utf-8")]
    if args.ids:
        want = args.ids.split(",")
        picked = [r for r in rows if r["financebench_id"] in want]   # dev split only, by design
        args.n = len(picked)
    else:
        picked = random.Random(args.seed).sample(rows, args.n)
    retriever = Retriever(db.connect())
    cache: dict = {}
    graphs = {w: build_graph(retriever, WRITERS[w], cache) for w in writers}
    totals = {w: {"cost": 0.0, "writer_cost": 0.0, "writer_s": 0.0, "answered": 0} for w in writers}
    billed = 0.0

    for i, row in enumerate(picked, 1):
        print(f"\n[{i}/{args.n}] {row['question'][:110]}", flush=True)
        print(f"      gold:    {row['answer'][:170]}")
        for w in writers:
            s = ask(graphs[w], row["question"])
            rec = to_json(s, row)
            (OUT / w).mkdir(parents=True, exist_ok=True)
            (OUT / w / f"{rec['id']}.json").write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
            wev = [e for e in rec["trace"] if e["node"].startswith("writer")]
            t = totals[w]
            t["cost"] += rec["total_cost"]
            t["writer_cost"] += sum(e["cost"] for e in wev)
            t["writer_s"] += sum(e["ms"] for e in wev) / 1000
            t["answered"] += rec["outcome"] == "answered"
            billed += sum(e["cost"] for e in rec["trace"]
                          if e.get("model") == "gemini-decision-1" and not e.get("cached"))
            rounds = sum(1 for e in rec["trace"] if e["node"] == "gate")
            print(f"      {w:<8} {rec['outcome']:<9} rounds={rounds} writer ${sum(e['cost'] for e in wev):.4f} "
                  f"{sum(e['ms'] for e in wev) / 1000:.1f}s | {(rec['answer'] or '')[:150]}", flush=True)

    print(f"\n{'writer':<9}{'answered':>9}{'writer $ (list)':>17}{'writer s':>10}{'pipeline $ (list)':>19}")
    for w, t in totals.items():
        print(f"{w:<9}{t['answered']:>6}/{args.n}{t['writer_cost']:>17.4f}{t['writer_s']:>10.1f}{t['cost']:>19.4f}")
    print(f"billed (Decisions only): ${billed:.4f}; traces in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
