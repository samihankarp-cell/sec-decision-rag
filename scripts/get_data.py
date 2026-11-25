"""Step 1: download FinanceBench (open sample) and make the locked dev/test split.

Run: uv run python scripts/get_data.py
Re-running is safe: files already on disk are skipped, and the split is
deterministic (seed 42), so it comes out identical every time.
"""
import hashlib
import json
import random
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

REPO = "https://raw.githubusercontent.com/patronus-ai/financebench/main"
DATA = Path(__file__).resolve().parents[1] / "data"
RAW, PDFS, SPLITS = DATA / "raw", DATA / "pdfs", DATA / "splits"
SEED, N_DEV = 42, 50


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(dest)


def stratified_split(questions: list[dict]) -> tuple[list[dict], list[dict]]:
    """Same share of each question_type in dev and test."""
    rng = random.Random(SEED)
    by_type = defaultdict(list)
    for q in sorted(questions, key=lambda q: q["financebench_id"]):
        by_type[q["question_type"]].append(q)
    dev, test = [], []
    for qtype in sorted(by_type):
        group = by_type[qtype]
        rng.shuffle(group)
        k = round(N_DEV * len(group) / len(questions))
        dev += group[:k]
        test += group[k:]
    return dev, test


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main() -> None:
    for name in ["financebench_open_source.jsonl", "financebench_document_information.jsonl"]:
        download(f"{REPO}/data/{name}", RAW / name)

    questions = [json.loads(l) for l in (RAW / "financebench_open_source.jsonl").open(encoding="utf-8")]
    docs = sorted({q["doc_name"] for q in questions})
    print(f"{len(questions)} questions over {len(docs)} filings")

    for i, doc in enumerate(docs, 1):
        download(f"{REPO}/pdfs/{doc}.pdf", PDFS / f"{doc}.pdf")
        print(f"\r  PDFs {i}/{len(docs)}", end="", flush=True)
    mb = sum(p.stat().st_size for p in PDFS.glob("*.pdf")) / 1e6
    print(f"\n  {mb:.0f} MB on disk")

    dev, test = stratified_split(questions)
    write_jsonl(SPLITS / "dev.jsonl", dev)
    write_jsonl(SPLITS / "test.jsonl", test)
    digest = hashlib.sha256((SPLITS / "test.jsonl").read_bytes()).hexdigest()
    (SPLITS / "test.sha256").write_text(digest + "\n")

    for name, rows in [("dev", dev), ("test", test)]:
        print(f"  {name}: {len(rows)}  {dict(Counter(q['question_type'] for q in rows))}")
    print(f"  test.jsonl sha256 {digest[:16]}...")


if __name__ == "__main__":
    main()
