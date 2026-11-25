"""Ranking showdown on the frozen dev candidates: Nemotron reranker vs Decisions API.

Both rankers re-sort the SAME 50 frozen pages per question
(data/results/candidates_dev.jsonl). The checker then finds where the gold
page landed. Prints scores only; per-question rows go to a results file.

  uv run python scripts/compare_rankers.py
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.decisions import rank_with_decisions  # noqa: E402
from secrag.retrieve import Hit, rerank  # noqa: E402

KS = (1, 3, 5, 10, 20)
RERANKER_PRICE_PER_M = 0.05  # DeepInfra list price for nemotron-3.5-rerank-8b (we pay $0 on NIM)


def gold_rank(order, cands, gold):
    return next((j for j, i in enumerate(order, 1) if (cands[i]["doc_name"], cands[i]["page"]) in gold), None)


def run_one(row):
    cands = row["candidates"]
    gold = {tuple(g) for g in row["gold"]}
    hits = [Hit(c["id"], c["doc_name"], "", 0, c["page"], c["header"], c["text"], 0.0, {"idx": i})
            for i, c in enumerate(cands)]
    passages = [f"{c['header']}\n\n{c['text']}" for c in cands]
    with ThreadPoolExecutor(2) as pool:  # both rankers at once; different providers
        fa = pool.submit(rerank, row["question"], hits)
        fb = pool.submit(rank_with_decisions, row["question"], passages)
        a, b = fa.result(), fb.result()
    a_order = [h.ranks["idx"] for h in a.hits]
    labels = [(b.probs.get(i, 0.0), (c["doc_name"], c["page"]) in gold) for i, c in enumerate(cands)]
    return {
        "id": row["id"],
        "search_rank": gold_rank(list(range(len(cands))), cands, gold),
        "reranker_rank": gold_rank(a_order, cands, gold),
        "decisions_rank": gold_rank(b.order, cands, gold),
        "reranker_ms": a.ms, "decisions_ms": b.ms,
        "reranker_tokens": a.tokens, "decisions_tokens": b.input_tokens,
        "reranker_rejected": a.rejected, "decisions_retries": len(b.errors),
        "decisions_probs_vs_gold": labels,
    }


def recall(ranks, k):
    return sum(r is not None and r <= k for r in ranks) / len(ranks)


def ece(pairs, bins=10):
    """Expected calibration error: average gap between stated probability and
    how often the page really was a gold page, weighted by bin size."""
    total, err = len(pairs), 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        bucket = [(p, y) for p, y in pairs if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if bucket:
            avg_p = sum(p for p, _ in bucket) / len(bucket)
            hit = sum(y for _, y in bucket) / len(bucket)
            err += len(bucket) / total * abs(avg_p - hit)
    return err


def main() -> None:
    rows = [json.loads(l) for l in (ROOT / "data" / "results" / "candidates_dev.jsonl").open(encoding="utf-8")]
    out = ROOT / "data" / "results" / "ranker_showdown_dev.jsonl"
    results = []
    with out.open("w", encoding="utf-8") as f:
        for i, row in enumerate(rows, 1):
            res = run_one(row)
            results.append(res)
            f.write(json.dumps(res) + "\n")
            f.flush()
            print(f"\r  {i}/{len(rows)}", end="", flush=True)

    n = len(results)
    s = [r["search_rank"] for r in results]
    a = [r["reranker_rank"] for r in results]
    b = [r["decisions_rank"] for r in results]
    big = 10 ** 9
    a_wins = sum((x or big) < (y or big) for x, y in zip(a, b))
    b_wins = sum((y or big) < (x or big) for x, y in zip(a, b))

    def med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2]

    a_tok = sum(r["reranker_tokens"] for r in results)
    b_tok = sum(r["decisions_tokens"] for r in results)
    print(f"\n\n== Ranking showdown: {n} dev questions, same 50 frozen pages each ==")
    print(f"gold page in the pile at all: {sum(x is not None for x in s)}/{n}")
    print(f"{'ranker':<22}" + "".join(f"Top{k:<5}" for k in KS))
    for name, ranks in (("search order (none)", s), ("Nemotron reranker", a), ("Decisions API", b)):
        print(f"{name:<22}" + "".join(f"{recall(ranks, k):<8.0%}" for k in KS))
    print(f"\nhead to head: reranker better {a_wins}, Decisions better {b_wins}, tie {n - a_wins - b_wins}")
    print(f"speed (median / slowest): reranker {med([r['reranker_ms'] for r in results]) / 1000:.1f}s / "
          f"{max(r['reranker_ms'] for r in results) / 1000:.1f}s   Decisions "
          f"{med([r['decisions_ms'] for r in results]) / 1000:.1f}s / {max(r['decisions_ms'] for r in results) / 1000:.1f}s")
    print(f"cost: reranker {a_tok:,} tokens = ${a_tok * RERANKER_PRICE_PER_M / 1e6:.3f} list (paid $0 on NIM)   "
          f"Decisions {b_tok:,} tokens = ${b_tok * 0.10 / 1e6:.3f} actually billed")
    pairs = [tuple(p) for r in results for p in r["decisions_probs_vs_gold"]]
    print(f"Decisions calibration: ECE {ece(pairs):.3f} over {len(pairs)} (page, prob) pairs "
          f"(0 = perfectly calibrated)")
    print(f"safety-filter refusals (reranker): {sum(r['reranker_rejected'] for r in results)}   "
          f"Decisions retries: {sum(r['decisions_retries'] for r in results)}")
    print(f"per-question rows: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
