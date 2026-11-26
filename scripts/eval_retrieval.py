"""Step 3: measure retrieval on the DEV split only.

Recall@k = share of questions where a gold evidence page (doc + page) is in
the top k results. Modes:
  normal:    whole corpus, company filter from the rewriter (the real setting)
  no_filter: whole corpus, no filter
  oracle:    restricted to the gold filing (separates "wrong filing" from "wrong page")

  uv run python scripts/eval_retrieval.py --embedder nim
  uv run python scripts/eval_retrieval.py --prompt v2 --structured --year-boost 0.01 --tag v2_struct_year
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.db import connect  # noqa: E402
from secrag.retrieve import Retriever, fuse, rerank, rerank_parallel, rewrite, strip_invented_years  # noqa: E402

KS = (5, 20, 50, 100)


def main(args) -> None:
    conn = connect()
    r = Retriever(conn, args.embedder)
    dev = [json.loads(l) for l in (ROOT / "data" / "splits" / "dev.jsonl").open(encoding="utf-8")]
    loaded = {row[0] for row in conn.execute("SELECT DISTINCT doc_name FROM chunks")}
    skipped = [q for q in dev if q["doc_name"] not in loaded]
    dev = [q for q in dev if q["doc_name"] in loaded]
    if skipped:
        print(f"note: {len(skipped)} dev questions skipped (their filing isn't loaded yet)")
    tag = args.tag or args.embedder
    out = ROOT / "data" / "results" / f"retrieval_dev_{tag}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    modes = args.modes.split(",")
    hits = {mode: {k: 0 for k in KS} for mode in modes}
    company_ok = parse_fail = 0
    rw_tokens = [0, 0]
    rw_ms: list[float] = []
    rr_tokens, rr_ms, rr_rejected = [0], [], [0]
    with out.open("w", encoding="utf-8") as f:
        for i, q in enumerate(dev, 1):
            gold = {(e["doc_name"], int(e["evidence_page_num"])) for e in q["evidence"]}
            rw = rewrite(q["question"], r.companies, prompt=args.prompt, structured=args.structured,
                         model=args.rewriter_model)
            rw_ms.append(rw.ms)
            if args.year_guard:
                rw.query = strip_invented_years(rw.query, q["question"])
            rw_tokens[0] += rw.tokens_in
            rw_tokens[1] += rw.tokens_out
            parse_fail += rw.query == q["question"]  # fell back to the raw question
            company_ok += rw.company == q["company"]
            boost = dict(year=rw.fiscal_year, year_boost=args.year_boost)
            def s(**kw):
                size = dict(k=args.pool, k_each=max(100, args.pool))
                res = r.search(rw.query, **kw, **boost, **size)
                if args.fuse_original:  # also search the untouched question, then merge
                    res = fuse(res, r.search(q["question"], **kw, **boost, **size), k=args.pool)
                if args.rerank:  # re-sort the pile; >50 is split into parallel shards of 50
                    rr = (rerank_parallel(q["question"], res, shard_size=50) if len(res) > 50
                          else rerank(q["question"], res))
                    rr_tokens[0] += rr.tokens
                    rr_ms.append(rr.ms)
                    rr_rejected[0] += rr.rejected
                    res = rr.hits
                return res

            mode_args = {"normal": dict(company=rw.company), "no_filter": {},
                         "oracle": dict(doc_name=q["doc_name"])}
            runs = {m: s(**mode_args[m]) for m in modes}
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
    print(f"\n\n== {tag}: {n} dev questions (prompt={args.prompt}, structured={args.structured}, "
          f"year_boost={args.year_boost}, rerank={args.rerank}, pool={args.pool}) ==")
    print(f"company picked correctly: {company_ok}/{n}   unparseable rewrites: {parse_fail}")
    rw_ms.sort()
    print(f"rewriter {args.rewriter_model}: {rw_tokens[0]:,} in / {rw_tokens[1]:,} out tokens, "
          f"median {rw_ms[len(rw_ms) // 2] / 1000:.1f} s, slowest {rw_ms[-1] / 1000:.1f} s")
    if args.rerank:
        rr_ms.sort()
        print(f"reranker: {len(rr_ms)} calls, {rr_tokens[0]:,} tokens, "
              f"wall time median {rr_ms[len(rr_ms) // 2]:.0f} ms, slowest {rr_ms[-1]:.0f} ms, "
              f"{rr_rejected[0]} passages refused by the safety filter")
    print(f"{'mode':<10}" + "".join(f"Recall@{k:<6}" for k in KS))
    for mode in modes:
        print(f"{mode:<10}" + "".join(f"{hits[mode][k] / n:<13.0%}" for k in KS))
    for mode in modes:  # where the gold page landed (rank numbers only)
        fr = [json.loads(l)["first_gold_rank"][mode] for l in out.open(encoding="utf-8")]
        b = {"1-5": 0, "6-20": 0, "21-50": 0, "missing": 0}
        for x in fr:
            b["missing" if x is None else "1-5" if x <= 5 else "6-20" if x <= 20 else "21-50"] += 1
        print(f"gold rank buckets ({mode}): {b}")
    print(f"per-question details: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--embedder", default="nim", choices=["nim", "gemini"])
    ap.add_argument("--prompt", default="v1", choices=["v1", "v2", "s1", "s2", "s3", "s4", "s124"])
    ap.add_argument("--structured", action="store_true")
    ap.add_argument("--year-boost", type=float, default=0.0)
    ap.add_argument("--year-guard", action="store_true", help="strip years the question doesn't contain")
    ap.add_argument("--fuse-original", action="store_true", help="also search the raw question and merge")
    ap.add_argument("--rerank", action="store_true", help="re-sort results with nemotron-3.5-rerank-8b")
    ap.add_argument("--rewriter-model", default="nvidia/nemotron-3.5-lightning-30b-a3b")
    ap.add_argument("--pool", type=int, default=50, help="how many search results go to the reranker")
    ap.add_argument("--modes", default="normal,no_filter,oracle")
    ap.add_argument("--tag", default="")
    main(ap.parse_args())
