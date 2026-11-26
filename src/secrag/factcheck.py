"""Fact check (Decisions) and the page-image fallback.

fact_check(): ONE Decisions call over the cited pages and the answer:
  claim_<j>      "Is claim j fully supported by the passages it cites?"
  number_<k>     "Does [Pk] state that <name> is <value> <unit>, for the company
                 and period the question asks about?"  (catches unit/period slips
                 the Python quote check can't see)
  contradiction  "Does anything in the passages contradict the answer?"
(Term: faithfulness / groundedness check, Self-RAG.)

FACT_THRESHOLD is a starting value, not tuned yet; it gets tuned on dev in
Step 6 and frozen before the test run.

page_fallback(): when the text gate never said "enough", send the WHOLE
filing pages (full page text plus a page image) of the best remaining
candidates. This catches tables the chunker split or mangled.
"""
import base64
import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from secrag import decisions
from secrag.writer import all_numbers

ROOT = Path(__file__).resolve().parents[2]
FACT_THRESHOLD = 0.5          # provisional; tuned on dev in Step 6
FALLBACK_PAGES = 3
IMAGE_DPI = 110


@dataclass
class FactCheck:
    passed: bool
    probs: dict[str, float]
    failed: list[str]             # human-readable reasons
    input_tokens: int = 0
    cost: float = 0.0
    ms: float = 0.0


def fact_check(question: str, answer: str, raw: dict, pages: dict[str, str],
               ask=decisions.ask, threshold: float = FACT_THRESHOLD) -> FactCheck:
    numbers = all_numbers(raw)
    cited = ({n.get("page") for n in numbers} |
             {p for c in raw.get("claims", []) for p in c.get("pages", [])})
    cited = sorted((p for p in cited if p in pages), key=lambda s: int(s[1:])) or list(pages)
    claims = raw.get("claims", [])
    text = "\n".join([f"Question: {question}", "", "Passages:"] + ["\n" + pages[p] for p in cited] +
                     ["", f"Answer: {answer}", "", "Claims:"] +
                     [f"[C{j}] {c['text']} (cites {', '.join(c['pages'])})" for j, c in enumerate(claims, 1)])
    qs = {f"claim_{j}": f"Is claim [C{j}] fully supported by the passages it cites?"
          for j in range(1, len(claims) + 1)}
    for k, n in enumerate(numbers, 1):
        what = (n.get("param") or "the figure").replace("_", " ")
        qs[f"number_{k}"] = (f"Does passage [{n.get('page')}] state that {what} is "
                             f"{n['value']} {n['unit']}, for the company and period the question asks about?")
    qs["contradiction"] = "Does anything in the passages contradict the answer?"
    a = ask(text, qs)
    failed = []
    for j, c in enumerate(claims, 1):
        if a.probs.get(f"claim_{j}", 0.0) < threshold:
            failed.append(f"claim not supported ({a.probs.get(f'claim_{j}', 0):.2f}): {c['text']}")
    for k, n in enumerate(numbers, 1):
        if a.probs.get(f"number_{k}", 0.0) < threshold:
            failed.append(f"number doubtful ({a.probs.get(f'number_{k}', 0):.2f}): "
                          f"{n['name']} = {n['value']} {n['unit']} on {n['page']}")
    if a.probs.get("contradiction", 0.0) >= threshold:
        failed.append(f"the passages may contradict the answer ({a.probs['contradiction']:.2f})")
    return FactCheck(not failed, a.probs, failed, a.input_tokens, a.cost, a.ms)


def feedback_for_writer(fc: FactCheck) -> str:
    return ("A fact check rejected parts of your previous answer. Fix them, using only the passages, "
            "and reply again in the same format:\n- " + "\n- ".join(fc.failed))


# --------------------------------------------------------------------------
# Page-image fallback
# --------------------------------------------------------------------------
def parsed_dir() -> Path:
    """Which parse the pipeline reads: data/parsed (pymupdf4llm, default) or,
    for v3, SECRAG_PARSED_DIR=parsed_nemo (Nemotron 3.5 Parse, 2026-11-25)."""
    return ROOT / "data" / os.environ.get("SECRAG_PARSED_DIR", "parsed")


@lru_cache(maxsize=128)
def _page_texts(doc_name: str) -> dict[int, str]:
    path = parsed_dir() / f"{doc_name}.jsonl"
    return {r["page"]: r["text"] for r in map(json.loads, path.open(encoding="utf-8"))}


def page_text(doc_name: str, page: int) -> str:
    return _page_texts(doc_name).get(page, "")


def page_png_b64(doc_name: str, page: int, dpi: int = IMAGE_DPI) -> str:
    import pymupdf

    with pymupdf.open(ROOT / "data" / "pdfs" / f"{doc_name}.pdf") as doc:
        pix = doc[page].get_pixmap(dpi=dpi)
        return base64.b64encode(pix.tobytes("png")).decode()


@dataclass
class Fallback:
    enough: bool
    prob: float
    pages: dict[str, str] = field(default_factory=dict)   # label -> whole-page block for the writer
    input_tokens: int = 0
    cost: float = 0.0
    ms: float = 0.0


def page_fallback(question: str, candidates: list, label_offset: int = 100,
                  ask=decisions.ask, images: bool = True,
                  enough_threshold: float | None = None) -> Fallback:
    """candidates: Hits, best first. Uses each one's whole page once (several
    chunks can share a page). Labels start at P101 so they never clash."""
    seen, picked = set(), []
    for h in candidates:
        if (h.doc_name, h.page) not in seen:
            seen.add((h.doc_name, h.page))
            picked.append(h)
        if len(picked) == FALLBACK_PAGES:
            break
    blocks, content = {}, [{"type": "text", "text": f"Question: {question}\n\nFull filing pages:"}]
    for i, h in enumerate(picked, 1):
        label = f"P{label_offset + i}"
        block = f"[{label}]\n{h.header}\n\n{page_text(h.doc_name, h.page)}"
        blocks[label] = block
        content.append({"type": "text", "text": "\n" + block})
        if images:
            content.append({"type": "image", "mime_type": "image/png", "data": page_png_b64(h.doc_name, h.page)})
    a = ask(content, {"enough": decisions.SUFFICIENCY_INSTRUCTION})
    prob = a.probs.get("enough", 0.0)
    from secrag.gate import ENOUGH_THRESHOLD

    thresh = ENOUGH_THRESHOLD if enough_threshold is None else enough_threshold
    return Fallback(prob >= thresh, prob, blocks, a.input_tokens, a.cost, a.ms)
