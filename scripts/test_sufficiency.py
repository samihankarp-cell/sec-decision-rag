"""Sufficiency test: can the Decisions API tell "these pages are enough to
answer" from "they're not"?

For each dev question (frozen candidates):
  1. The Nemotron reranker orders the 50 frozen pages (free).
  2. Set A = reranker top 5 (the set the agent would really use).
     Set B = reranker ranks 11-15 (a deliberate "wrong drawer" set, so there
     are enough not-enough examples; with ~92% top-5 recall, set A alone has
     only ~4 negatives).
  3. One Decisions call per set, one yes/no question:
     "Do these passages, taken together, contain the information needed to
     answer the question?"
  4. Label = 1 if any FinanceBench gold page is in the set, else 0.

Reports how well the probability separates the two (AUROC), what happens at
a few thresholds, and the exact cost. Scores only.

  uv run python scripts/test_sufficiency.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.decisions import PRICE_PER_M_INPUT, client, MODEL  # noqa: E402
from secrag.retrieve import Hit, rerank  # noqa: E402

SUFFICIENCY = ("Do these passages, taken together, contain the information needed to answer the "
               "question? Answer yes only if the question could be fully answered from them alone.")
SETS = {"top5": (0, 5), "ranks11_15": (10, 15)}


def ask(question: str, passages: list[str]):
    import time

    text = "\n".join([f"Question: {question}", "", "Passages:"] +
                     [f"\n[P{i}]\n{p}" for i, p in enumerate(passages, 1)])
    for attempt in range(6):
        t = time.perf_counter()
        try:
            resp = client().decisions.create(model=MODEL, input=text, questions={
                "enough": {"type": "noul", "instructions": SUFFICIENCY}})
            usage = getattr(resp, "usage", None)
            return (float(resp.answers["enough"].noul),
                    int(getattr(usage, "total_input_tokens", 0) or 0),
                    (time.perf_counter() - t) * 1000)
        except Exception as e:
            if attempt == 5:
                raise
            time.sleep(60 if "429" in str(e) else min(2 ** attempt, 30))


def auroc(pairs):
    """Chance that a random 'enough' set gets a higher probability than a random
    'not enough' set (1.0 = perfect separation, 0.5 = coin flip)."""
    pos = [p for p, y in pairs if y]
    neg = [p for p, y in pairs if not y]
    if not pos or not neg:
        return float("nan")
    wins = sum((a > b) + 0.5 * (a == b) for a in pos for b in neg)
    return wins / (len(pos) * len(neg))


def main() -> None:
    rows = [json.loads(l) for l in (ROOT / "data" / "results" / "candidates_dev.jsonl").open(encoding="utf-8")]
    out = ROOT / "data" / "results" / "sufficiency_dev.jsonl"
    results, tokens, times = [], 0, []
    with out.open("w", encoding="utf-8") as f:
        for i, row in enumerate(rows, 1):
            cands = row["candidates"]
            gold = {tuple(g) for g in row["gold"]}
            hits = [Hit(c["id"], c["doc_name"], "", 0, c["page"], c["header"], c["text"], 0.0, {"idx": j})
                    for j, c in enumerate(cands)]
            order = [h.ranks["idx"] for h in rerank(row["question"], hits).hits]
            for name, (lo, hi) in SETS.items():
                idx = order[lo:hi]
                label = int(any((cands[j]["doc_name"], cands[j]["page"]) in gold for j in idx))
                prob, tok, ms = ask(row["question"], [f"{cands[j]['header']}\n\n{cands[j]['text']}" for j in idx])
                tokens += tok
                times.append(ms)
                rec = {"id": row["id"], "set": name, "label": label, "prob": prob, "tokens": tok, "ms": ms}
                results.append(rec)
                f.write(json.dumps(rec) + "\n")
                f.flush()
            print(f"\r  {i}/{len(rows)}", end="", flush=True)

    print(f"\n\n== Sufficiency test: {len(rows)} dev questions, {len(results)} Decisions calls ==")
    for name in SETS:
        sub = [r for r in results if r["set"] == name]
        print(f"set {name:<11}: gold page present in {sum(r['label'] for r in sub)}/{len(sub)}")
    pairs = [(r["prob"], r["label"]) for r in results]
    print(f"AUROC (all sets): {auroc(pairs):.2f}   (1.0 perfect, 0.5 coin flip)")
    print(f"{'threshold':<10}{'says enough & right page there':<34}{'says enough but page missing':<32}")
    pos = [p for p, y in pairs if y]
    neg = [p for p, y in pairs if not y]
    for th in (0.3, 0.5, 0.7, 0.9):
        print(f"{th:<10}{sum(p >= th for p in pos):>4}/{len(pos):<29}{sum(p >= th for p in neg):>4}/{len(neg)}")
    for name in SETS:
        sub = [r for r in results if r["set"] == name]
        for lab in (1, 0):
            ps = sorted(r["prob"] for r in sub if r["label"] == lab)
            if ps:
                print(f"  {name}, gold {'present' if lab else 'missing'}: n={len(ps)}, "
                      f"median prob {ps[len(ps) // 2]:.2f}")
    times.sort()
    print(f"cost: {tokens:,} tokens = ${tokens * PRICE_PER_M_INPUT / 1e6:.3f}   "
          f"speed median {times[len(times) // 2] / 1000:.1f}s, slowest {times[-1] / 1000:.1f}s")


if __name__ == "__main__":
    main()
