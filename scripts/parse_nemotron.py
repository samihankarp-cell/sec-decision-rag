"""Re-parse every filing page with NVIDIA Nemotron 3.5 Parse (2026-11-25).

Output: data/parsed_nemo/<doc>.jsonl, the same shape as data/parsed
({"doc_name", "page" (0-based), "text"}) plus "source". The old parse in
data/parsed is left untouched.

Resumable per page: each raw reply is appended to
data/parsed_nemo/raw/<doc>.raw.jsonl as soon as it arrives, so a crash or a
restart loses nothing. A filing's clean .jsonl is written once all its pages
are in. A page that fails, is cut off (finish_reason "length") or comes back
empty keeps its old pymupdf4llm text, marked source="pymupdf4llm".

The work is network-bound (NVIDIA's servers); rendering a page image is light,
so one process with a few threads is enough. The NIM rate limiter caps the
calls at ~76/min over both keys.

Run: .venv/Scripts/python -u scripts/parse_nemotron.py [--threads 4] [--docs A B ...]
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pymupdf  # noqa: E402

from secrag import nemoparse  # noqa: E402

DATA = ROOT / "data"
PDFS, OLD, OUT = DATA / "pdfs", DATA / "parsed", DATA / "parsed_nemo"
RAW = OUT / "raw"
_lock = threading.Lock()


def old_pages(doc: str) -> dict[int, str]:
    path = OLD / f"{doc}.jsonl"
    return {r["page"]: r["text"] for r in map(json.loads, path.open(encoding="utf-8"))}


def all_records(doc: str) -> dict[int, list[dict]]:
    """Every raw reply per page (a page has two after a --recheck retry)."""
    path = RAW / f"{doc}.raw.jsonl"
    out: dict[int, list[dict]] = {}
    if not path.exists():
        return out
    for line in path.open(encoding="utf-8"):
        try:
            r = json.loads(line)
            out.setdefault(r["page"], []).append(r)
        except json.JSONDecodeError:
            pass            # a line cut off by a crash: that page is simply redone
    return out


def done_pages(doc: str) -> dict[int, dict]:
    return {p: recs[-1] for p, recs in all_records(doc).items()}


def best_text(old: str, recs: list[dict]) -> tuple[str | None, str]:
    """The first reply for a page that finished and passes the safety check,
    else (None, reason of the last failure)."""
    why = "no reply"
    for r in recs:
        if r.get("finish") != "stop":
            why = f"finish={r.get('finish')}"
            continue
        text = nemoparse.clean(r.get("content", ""))
        ok, why = nemoparse.page_check(old, text)
        if ok:
            return text, "ok"
    return None, why


def parse_page(doc: str, page: int) -> dict:
    t = time.perf_counter()
    rec = {"page": page}
    try:
        png = nemoparse.render(pymupdf.open(PDFS / f"{doc}.pdf"), page)
        res = nemoparse.parse_png(png)
        rec.update(content=res.get("content") or "", finish=res.get("finish_reason"),
                   tokens=(res.get("usage") or {}).get("output_tokens", 0))
    except Exception as e:  # noqa: BLE001 - keep going; the page falls back to its old text
        rec.update(content="", finish="error", error=str(e)[:300], tokens=0)
    rec["secs"] = round(time.perf_counter() - t, 2)
    with _lock, (RAW / f"{doc}.raw.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def finish_doc(doc: str) -> dict:
    """Write the clean per-page file once every page has a raw reply."""
    old, raw = old_pages(doc), all_records(doc)
    stats = {"nemo": 0, "fallback": 0}
    tmp = (OUT / f"{doc}.jsonl").with_suffix(".part")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for page in sorted(old):
            text, why = best_text(old[page], raw.get(page, []))
            row = {"doc_name": doc, "page": page}
            if text is None:
                row.update(text=old[page], source="pymupdf4llm", fallback_reason=why)
                stats["fallback"] += 1
            else:
                row.update(text=text, source="nemotron-3.5-parse")
                stats["nemo"] += 1
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp.replace(OUT / f"{doc}.jsonl")
    return stats


def recheck(docs: list[str], threads: int, dry_run: bool) -> None:
    """Retry once each page whose replies all fail the check (and that has
    not been retried yet), then rewrite every filing's file."""
    jobs, reasons = [], {}
    for doc in docs:
        old, raw = old_pages(doc), all_records(doc)
        if any(p not in raw for p in old):
            print(f"  skip {doc}: not fully parsed yet", flush=True)
            continue
        for page in old:
            text, why = best_text(old[page], raw[page])
            if text is None and len(raw[page]) < 2:
                jobs.append((doc, page))
                key = why.split(" ")[0] if not why.startswith("finish") else why
                reasons[key] = reasons.get(key, 0) + 1
    print(f"{len(jobs)} pages fail the check and get one retry: {reasons}", flush=True)
    if dry_run:
        return
    with ThreadPoolExecutor(max_workers=threads) as pool:
        for i, _ in enumerate(as_completed([pool.submit(parse_page, d, p) for d, p in jobs]), 1):
            if i % 50 == 0:
                print(f"  retried {i}/{len(jobs)}", flush=True)
    total = {"nemo": 0, "fallback": 0}
    for doc in docs:
        if (RAW / f"{doc}.raw.jsonl").exists() and not any(p not in all_records(doc) for p in old_pages(doc)):
            s = finish_doc(doc)
            total = {k: total[k] + s[k] for k in total}
    print(f"recheck done: {total}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--docs", nargs="*", help="only these filings (default: all)")
    ap.add_argument("--recheck", action="store_true",
                    help="after the main run: retry once every page that fails the safety check, "
                         "then rewrite each filing's file")
    ap.add_argument("--dry-run", action="store_true", help="with --recheck: only count, no calls")
    args = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    docs = args.docs or sorted(p.stem for p in OLD.glob("*.jsonl"))
    if args.recheck:
        recheck(docs, args.threads, args.dry_run)
        return
    docs = [d for d in docs if not (OUT / f"{d}.jsonl").exists()]
    jobs, remaining = [], {}
    for doc in docs:
        todo = [p for p in old_pages(doc) if p not in done_pages(doc)]
        remaining[doc] = len(todo)
        jobs += [(doc, p) for p in todo]
    print(f"{len(docs)} filings, {len(jobs)} pages to parse, {args.threads} threads", flush=True)
    start, n, tokens, bad = time.time(), 0, 0, 0
    for doc in [d for d in docs if remaining[d] == 0]:
        print(f"  finished {doc}: {finish_doc(doc)}", flush=True)
    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        futures = {pool.submit(parse_page, d, p): d for d, p in jobs}
        for fut in as_completed(futures):
            doc, rec = futures[fut], fut.result()
            n, tokens = n + 1, tokens + rec["tokens"]
            if rec["finish"] != "stop":
                bad += 1
                print(f"  ! {doc} p{rec['page']}: {rec['finish']} {rec.get('error', '')[:150]}", flush=True)
            remaining[doc] -= 1
            if remaining[doc] == 0:
                print(f"  finished {doc}: {finish_doc(doc)}", flush=True)
            if n % 200 == 0:
                rate = n / (time.time() - start) * 60
                print(f"  [{n}/{len(jobs)}] {rate:.0f} pages/min, {tokens:,} output tokens, "
                      f"{bad} problem pages, ~{(len(jobs) - n) / max(rate, 1):.0f} min left", flush=True)
    print(f"done: {n} pages in {(time.time() - start) / 60:.1f} min, {tokens:,} output tokens, "
          f"{bad} problem pages", flush=True)


if __name__ == "__main__":
    main()
