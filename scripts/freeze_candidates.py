"""Freeze the top-50 candidate pages per dev question, so every ranker in the
ranking comparison sees the EXACT same pages.

Uses the locked pipeline (rewrite -> search twice -> merge) WITHOUT reranking.
Output: data/results/candidates_dev.jsonl, one line per question:
  {"id", "question", "gold": [[doc, page], ...], "candidates": [{id, doc_name, page, header, text, search_rank}]}
Gold pages are stored only so the checker can score; rankers never see them.

  uv run python scripts/freeze_candidates.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.db import connect  # noqa: E402
from secrag.retrieve import PIPELINE, Retriever, run_retrieval  # noqa: E402


def main() -> None:
    r = Retriever(connect())
    cfg = {**PIPELINE, "rerank": False}
    dev = [json.loads(l) for l in (ROOT / "data" / "splits" / "dev.jsonl").open(encoding="utf-8")]
    out = ROOT / "data" / "results" / "candidates_dev.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for i, q in enumerate(dev, 1):
            res = run_retrieval(r, q["question"], cfg)
            f.write(json.dumps({
                "id": q["financebench_id"],
                "question": q["question"],
                "gold": sorted({(e["doc_name"], int(e["evidence_page_num"])) for e in q["evidence"]}),
                "candidates": [{"id": h.id, "doc_name": h.doc_name, "page": h.page, "header": h.header,
                                "text": h.text, "search_rank": j} for j, h in enumerate(res.hits, 1)],
            }, ensure_ascii=False) + "\n")
            print(f"\r  {i}/{len(dev)}", end="", flush=True)
    print(f"\nfrozen {len(dev)} questions -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
