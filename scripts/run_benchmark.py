"""Step 5+ benchmark runner: runs one decider config over a split, resumable.

Usage:
  uv run python scripts/run_benchmark.py --config D4 --split dev --workers 2
  uv run python scripts/run_benchmark.py --config D4 --split dev --grade ultra,kimi
  uv run python scripts/run_benchmark.py --config D4 --split dev --grade-only ultra,kimi
"""
import argparse
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag import db, deciders, grader  # noqa: E402
from secrag.agent import ask, build_graph  # noqa: E402
from secrag.retrieve import Retriever  # noqa: E402
from secrag.writer import WRITERS  # noqa: E402

RUNS_DIR = ROOT / "data" / "results" / "runs"
LEDGER_PATH = ROOT / "data" / "results" / "spend_ledger.jsonl"
PAID_MODELS = {"gemini-decision-1", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"}


def _billed_cost(trace: list[dict]) -> float:
    return sum(
        e.get("cost", 0.0)
        for e in trace
        if e.get("model") in PAID_MODELS and not e.get("cached")
    )


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] * (c - k) + s[c] * (k - f)


def _record_from_state(state: dict, row: dict, config: str) -> dict:
    g = state.get("gate")
    return {
        "id": row["financebench_id"],
        "config": config,
        "question_type": row.get("question_type"),
        "company": row.get("company"),
        "question": row["question"],
        "gold_answer": row["answer"],
        "gold_pages": [(e["doc_name"], e["evidence_page_num"]) for e in row.get("evidence", [])],
        "outcome": state.get("outcome"),
        "answer": state.get("answer"),
        "reason": state.get("reason"),
        "kept_pages": [
            {"label": p.label, "doc": p.hit.doc_name, "page": p.hit.page, "score": p.score}
            for p in (g.kept if g else [])
        ],
        "total_cost": state["total_cost"],
        "billed_cost": _billed_cost(state["trace"]),
        "total_ms": state["total_ms"],
        "trace": state["trace"],
        "grades": {},
    }


def _append_ledger(what: str, billed_usd: float, list_usd: float) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "what": what,
        "billed_usd": round(billed_usd, 6),
        "list_usd": round(list_usd, 6),
    }
    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _summarize(records: list[dict], grade_keys: list[str]) -> None:
    n = len(records)
    if n == 0:
        print("No records.")
        return
    answered = [r for r in records if r.get("outcome") == "answered"]
    abstained = [r for r in records if r.get("outcome") != "answered"]
    latencies = [r.get("total_ms", 0.0) for r in records]
    list_total = sum(r.get("total_cost", 0.0) for r in records)
    billed_total = sum(r.get("billed_cost", 0.0) for r in records)

    print("\n=== Benchmark Summary ===")
    print(f"Questions: {n} | Answered: {len(answered)} | Abstained: {len(abstained)} "
          f"({len(abstained) / n * 100:.1f}%)")
    print(f"Cost/q (list): ${list_total / n:.5f} | Total list: ${list_total:.4f} | "
          f"Total billed: ${billed_total:.4f}")
    print(f"Latency p50: {_percentile(latencies, 50) / 1000:.2f}s | "
          f"p95: {_percentile(latencies, 95) / 1000:.2f}s")

    for gk in grade_keys:
        graded = [r for r in records if gk in (r.get("grades") or {})]
        if not graded:
            continue
        correct = sum(1 for r in graded if r["grades"][gk]["verdict"] == "correct")
        ans_graded = [r for r in graded if r.get("outcome") == "answered"]
        ans_correct = sum(1 for r in ans_graded if r["grades"][gk]["verdict"] == "correct")
        acc = correct / len(graded) * 100
        sel_acc = (ans_correct / len(ans_graded) * 100) if ans_graded else 0.0
        g_cost = sum(r["grades"][gk].get("cost", 0.0) for r in graded)
        print(f"Grader [{gk}]: Accuracy {correct}/{len(graded)} ({acc:.1f}%) | "
              f"Selective accuracy {ans_correct}/{len(ans_graded)} ({sel_acc:.1f}%) | "
              f"Grader list cost ${g_cost:.4f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="D4", choices=list(deciders.CONFIGS))
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="optional cap on questions (0 = all)")
    ap.add_argument("--grade", default="", help="comma-separated graders: ultra,kimi")
    ap.add_argument("--grade-only", default="", help="skip running agent; grade existing traces with ultra,kimi")
    ap.add_argument("--enough-threshold", type=float, default=None)
    ap.add_argument("--fact-threshold", type=float, default=None)
    ap.add_argument("--writer", default="super", choices=list(WRITERS),
                    help="writer model; a non-default writer saves to runs/<config>_<writer>/")
    args = ap.parse_args()
    writer_model = WRITERS[args.writer]
    run_name = args.config if args.writer == "super" else f"{args.config}_{args.writer}"

    cfg = deciders.get_config(args.config)
    if args.enough_threshold is not None or args.fact_threshold is not None:
        from dataclasses import replace
        cfg = replace(
            cfg,
            enough_threshold=args.enough_threshold if args.enough_threshold is not None else cfg.enough_threshold,
            fact_threshold=args.fact_threshold if args.fact_threshold is not None else cfg.fact_threshold,
        )

    workers = max(1, min(args.workers, 3))
    split_path = ROOT / "data" / "splits" / f"{args.split}.jsonl"
    rows = [json.loads(l) for l in split_path.open(encoding="utf-8")]
    if args.limit > 0:
        rows = rows[:args.limit]

    out_dir = RUNS_DIR / run_name / args.split
    out_dir.mkdir(parents=True, exist_ok=True)

    if not args.grade_only:
        todo = [r for r in rows if not (out_dir / f"{r['financebench_id']}.json").exists()]
        print(f"[{run_name}/{args.split}] total={len(rows)} cached={len(rows) - len(todo)} todo={len(todo)} workers={workers}")
        if todo:
            local = threading.local()
            write_lock = threading.Lock()
            new_billed = 0.0
            new_list = 0.0

            def _get_graph():
                if not hasattr(local, "graph"):
                    ret = Retriever(db.connect())
                    local.graph = build_graph(ret, writer_model, config=cfg)
                return local.graph

            def _run_one(row: dict) -> dict:
                g = _get_graph()
                state = ask(g, row["question"])
                rec = _record_from_state(state, row, run_name)
                path = out_dir / f"{rec['id']}.json"
                with write_lock:
                    path.write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
                return rec

            t0 = time.perf_counter()
            done = 0
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {ex.submit(_run_one, r): r for r in todo}
                for fut in as_completed(futs):
                    rec = fut.result()
                    done += 1
                    new_billed += rec["billed_cost"]
                    new_list += rec["total_cost"]
                    print(f"  [{done}/{len(todo)}] {rec['id']} {rec['outcome']:<9} "
                          f"{rec['total_ms']/1000:.1f}s billed=${rec['billed_cost']:.4f}", flush=True)
            elapsed = time.perf_counter() - t0
            print(f"Finished {done} questions in {elapsed:.1f}s (new billed=${new_billed:.4f}, list=${new_list:.4f})")
            _append_ledger(f"run_benchmark {run_name} {args.split} ({done} q)", new_billed, new_list)

    records = []
    for r in rows:
        p = out_dir / f"{r['financebench_id']}.json"
        if p.exists():
            records.append(json.loads(p.read_text(encoding="utf-8")))

    grade_spec = args.grade_only or args.grade
    grade_keys = [k.strip() for k in grade_spec.split(",") if k.strip()]
    if grade_keys:
        for gk in grade_keys:
            model = grader.GRADER_MODELS[gk]
            to_grade = [rec for rec in records if gk not in (rec.get("grades") or {})]
            print(f"[grade:{gk}] model={model} todo={len(to_grade)}/{len(records)}")
            if to_grade:
                lock = threading.Lock()
                g_list = 0.0

                def _grade_one(rec: dict) -> tuple[str, dict]:
                    res = grader.grade(
                        rec["question"], rec["gold_answer"],
                        rec.get("answer") or "", rec.get("outcome") or "abstained",
                        model=model,
                    )
                    g_obj = {
                        "verdict": res.verdict,
                        "reason": res.reason,
                        "model": res.model,
                        "tokens_in": res.tokens_in,
                        "tokens_out": res.tokens_out,
                        "cost": res.cost,
                        "ms": res.ms,
                    }
                    p = out_dir / f"{rec['id']}.json"
                    with lock:
                        rec.setdefault("grades", {})[gk] = g_obj
                        p.write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
                    return rec["id"], g_obj

                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = [ex.submit(_grade_one, rec) for rec in to_grade]
                    done = 0
                    for fut in as_completed(futs):
                        qid, g_obj = fut.result()
                        done += 1
                        g_list += g_obj["cost"]
                        print(f"  [{gk} {done}/{len(to_grade)}] {qid} -> {g_obj['verdict']}", flush=True)
                _append_ledger(f"grade {run_name} {args.split} [{gk}] ({len(to_grade)} q)", 0.0, g_list)

    _summarize(records, grade_keys or list(grader.GRADER_MODELS))


if __name__ == "__main__":
    main()
