"""Step 2a: turn every filing PDF into per-page Markdown (tables kept as tables).

pymupdf4llm takes ~1.4 s per page, and there are ~12,000 pages, so documents
are parsed in parallel worker processes. Output: data/parsed/<doc>.jsonl, one
line per page: {"doc_name", "page" (0-based, same as FinanceBench), "text"}.
Re-running skips documents already parsed.

Run: uv run python scripts/parse_pdfs.py [--workers 20]
"""
import argparse
import json
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
PDFS, OUT = DATA / "pdfs", DATA / "parsed"


def cap_threads(n: int) -> None:
    """pymupdf4llm's layout model (onnxruntime) uses every core by default.

    On a thin laptop that overheats it, so each session is capped to n threads.
    """
    import onnxruntime as ort

    if getattr(ort.InferenceSession, "_capped", False):
        return
    original = ort.InferenceSession

    class Capped(original):
        _capped = True

        def __init__(self, path, sess_options=None, providers=None, **kw):
            so = sess_options or ort.SessionOptions()
            so.intra_op_num_threads = n
            so.inter_op_num_threads = 1
            super().__init__(path, sess_options=so, providers=providers, **kw)

    ort.InferenceSession = Capped


def parse_one(pdf: Path, threads: int = 2) -> tuple[str, int, float]:
    warnings.filterwarnings("ignore")
    cap_threads(threads)
    import pymupdf
    import pymupdf4llm

    start = time.time()
    out = OUT / f"{pdf.stem}.jsonl"
    tmp = out.with_suffix(".part")
    n_pages = pymupdf.open(pdf).page_count
    try:
        pages = pymupdf4llm.to_markdown(str(pdf), page_chunks=True, show_progress=False)
        texts = [p["text"] for p in pages]
    except Exception as e:  # fall back to plain text rather than lose the filing
        print(f"\n  {pdf.stem}: markdown failed ({e}); using plain text", file=sys.stderr)
        doc = pymupdf.open(pdf)
        texts = [doc[i].get_text() for i in range(n_pages)]
    if len(texts) != n_pages:
        raise RuntimeError(f"{pdf.stem}: {len(texts)} pages parsed, PDF has {n_pages}")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for i, text in enumerate(texts):
            f.write(json.dumps({"doc_name": pdf.stem, "page": i, "text": text}, ensure_ascii=False) + "\n")
    tmp.replace(out)
    return pdf.stem, n_pages, time.time() - start


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--threads", type=int, default=2, help="CPU threads per worker")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [p for p in sorted(PDFS.glob("*.pdf")) if not (OUT / f"{p.stem}.jsonl").exists()]
    print(f"{len(todo)} filings to parse: {args.workers} workers x {args.threads} threads", flush=True)
    start, pages = time.time(), 0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(parse_one, p, args.threads) for p in todo]
        for i, fut in enumerate(as_completed(futures), 1):
            name, n, secs = fut.result()
            pages += n
            print(f"  [{i}/{len(todo)}] {name}: {n} pages in {secs:.0f}s", flush=True)
    print(f"done: {pages} pages in {(time.time() - start) / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
