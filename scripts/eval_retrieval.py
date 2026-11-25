"""Step 3: measure retrieval on the DEV split only.

Recall@k = share of questions where a gold evidence page (doc + page) is in
the top k results. Run for each embedding model, in two modes:
  normal: whole corpus, company filter from the rewriter (the real setting)
  oracle: restricted to the gold filing (separates "wrong filing" from "wrong page")

  uv run python scripts/eval_retrieval.py nim
  uv run python scripts/eval_retrieval.py gemini
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.db import connect  # noqa: E402
from secrag.retrieve import Retriever, rewrite  # noqa: E402

KS = (5, 20, 50)


def main(embedder: str) -> None:
    conn = connect()
    r = Retriever(conn, embedder)
    dev = [json.loads(l) for l in (ROOT / "data" / "splits" / "dev.jsonl").open(encoding="utf-8")]
    loaded = {row[0] for row in conn.execute("SELECT DISTINCT doc_name FROM chunks")}
    skipped = [q for q in dev if q["doc_name"] not in loaded]
    dev = [q for q in dev if q["doc_name"] in loaded]
    if skipped:
        print(f"note: {len(skipped)} dev questions skipped (their filing isn't loaded yet)")
    out = ROOT / "data" / "results" / f"retrieval_dev_{embedder}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    hits = {mode: {k: 0 for k in KS} for mode in ("normal", "oracle", "no_filter")}
    company_ok = 0
    rw_tokens = [0, 0]
    with out.open("w", encoding="utf-8") as f:
        for i, q in enumerate(dev, 1):
            gold = {(e["doc_name"], int(e["evidence_page_num"])) for e in q["evidence"]}
            rw = rewrite(q["question"], r.companies)
            rw_tokens[0] += rw.tokens_in
            rw_tokens[1] += rw.tokens_out
            company_ok += rw.company == q["company"]
            runs = {
                "normal": r.search(rw.query, company=rw.company),
                "no_filter": r.search(rw.query),
                "oracle": r.search(rw.query, doc_name=q["doc_name"]),
            }
            first_rank = {}
            for mode, res in runs.items():
                pages = [(h.doc_name, h.page) for h in res]
                rank = next((j for j, p in enumerate(pages, 1) if p in gold), None)
                first_rank[mode] = rank
                for k in KS:
                    hits[mode][k] += rank is not None and rank <= k
            f.write(json.dumps({"id": q["financebench_id"], "question": q["question"],
                                "rewrite": rw.query, "company_pred": rw.company, "company_gold": q["company"],
                                "year_pred": rw.fiscal_year, "first_gold_rank": first_rank}) + "\n")
            print(f"\r  {i}/{len(dev)}", end="", flush=True)

    n = len(dev)
    print(f"\n\n== {embedder}: {n} dev questions ==")
    print(f"company picked correctly by rewriter: {company_ok}/{n} ({company_ok / n:.0%})")
    print(f"rewriter tokens: {rw_tokens[0]:,} in / {rw_tokens[1]:,} out")
    print(f"{'mode':<10}" + "".join(f"Recall@{k:<6}" for k in KS))
    for mode in ("normal", "no_filter", "oracle"):
        print(f"{mode:<10}" + "".join(f"{hits[mode][k] / n:<13.0%}" for k in KS))
    print(f"per-question details: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "nim")
