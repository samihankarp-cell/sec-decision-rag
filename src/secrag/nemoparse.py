"""Page parsing with NVIDIA Nemotron 3.5 Parse (user's call, 2026-11-25).

Why: the old parser (pymupdf4llm) printed every table cell on its own line on
the main financial statements, so a label like "Total revenues" sat several
lines from its numbers. Pilot on 20 dev gold pages: the same 1,322 numbers,
0 misread table numbers, and numbers on the same line as a label 46% -> 97%.
One chart was read with the wrong labels (U.S. sales given as Europe), so
chart blocks are dropped; the old parser skipped charts anyway.

The model takes one page image (max 1664 x 2048) and returns Markdown text
with layout tags and LaTeX tables. clean() turns that into plain text with
"| a | b |" table rows, the shape the rest of the pipeline already reads.
"""
import json
import re
import time
import urllib.error
import urllib.request
import uuid

from secrag import nim

URL = "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-parse/parse"
MODEL = "nvidia/nemotron-3.5-parse"
MAX_W, MAX_H = 1664, 2048
MAX_TOKENS = 8192

_BOX = re.compile(r"<x_[\d.]+><y_[\d.]+>")
_CLASS = re.compile(r"<class_[A-Za-z\-]+>")
_CHART = re.compile(r"<chart\b.*?</chart>", re.S)
_TABULAR = re.compile(r"\\begin\{tabular\}(?:\{[^}]*\})?(.*?)\\end\{tabular\}", re.S)
_CELL_SPLIT = re.compile(r"(?<!\\)&")
_ROW_SPLIT = re.compile(r"\\\\")
_SPAN = re.compile(r"\\multi(?:column|row)\{[^}]*\}\{[^}]*\}\{((?:[^{}]|\{[^{}]*\})*)\}")
_ONE_ARG = re.compile(r"\\(?:thead|textbf|textit|text|emph|underline)\{((?:[^{}]|\{[^{}]*\})*)\}")
_ESCAPES = [("\\$", "$"), ("\\%", "%"), ("\\&", "&"), ("\\_", "_"), ("\\#", "#"),
            ("\\mbox{}", ""), ("\\linebreak{}", " "), ("\\linebreak", " "), ("\\bullet", "•"),
            ("\\hline", ""), ("\\newline", " ")]


def _latex_bits(s: str) -> str:
    for _ in range(3):                      # nested \thead{\mbox{}} etc.
        s = _SPAN.sub(r"\1", s)
        s = _ONE_ARG.sub(r"\1", s)
    for a, b in _ESCAPES:
        s = s.replace(a, b)
    return s


def _table(m: re.Match) -> str:
    rows = []
    for raw in _ROW_SPLIT.split(m.group(1)):
        if not raw.strip():
            continue
        cells = [_latex_bits(c).strip() for c in _CELL_SPLIT.split(raw)]
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def clean(content: str) -> str:
    """Nemotron Parse output -> plain page text. Drops charts and layout tags,
    turns LaTeX tables into "| a | b |" rows (one table row per line)."""
    s = _CHART.sub("", content or "")
    s = _BOX.sub("", s)
    s = _CLASS.sub("", s)
    s = _TABULAR.sub(_table, s)
    s = _latex_bits(s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


# --------------------------------------------------------------------------
# Page safety check (user's OK, 2026-11-25). The full run showed two silent
# failures that still end with finish_reason "stop": a skipped block (Amcor
# 2020 balance sheet lost its whole equity section) and gibberish (an exhibit
# letter came back as "the number of users..."). The PDF's own text layer
# (the old parse) has exact numbers, so it is the reference: the new text
# must keep nearly all of them and must not be far shorter.
# --------------------------------------------------------------------------
MIN_NUMBER_SHARE = 0.98
MIN_LENGTH_SHARE = 0.5
_NUM = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.,])\d+\.\d+|(?<![\w.,])\d{2,}(?![\w,])")


def _numbers(s: str) -> "collections.Counter[str]":
    import collections
    return collections.Counter(n.replace(",", "") for n in _NUM.findall(s or ""))


def page_check(old: str, new: str) -> tuple[bool, str]:
    """(ok, reason). old = the PDF text layer's text for the page."""
    if not (new or "").strip():
        return False, "empty output"
    o, n = _numbers(old), _numbers(new)
    total = sum(o.values())
    if total:
        kept = total - sum((o - n).values())
        if kept / total < MIN_NUMBER_SHARE:
            return False, f"kept {kept}/{total} numbers"
    if len(old.strip()) > 200 and len(new) < MIN_LENGTH_SHARE * len(old):
        return False, f"much shorter ({len(new)} vs {len(old)} chars)"
    return True, "ok"


def render(pdf, page: int) -> bytes:
    """One PDF page (an open pymupdf document) as a PNG within the model's max size."""
    import pymupdf
    p = pdf[page]
    zoom = min(MAX_W / p.rect.width, MAX_H / p.rect.height)
    return p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


class ParseError(RuntimeError):
    pass


def parse_png(png: bytes, retries: int = 6, timeout: int = 120) -> dict:
    """POST one page image; returns the JSON reply (content, finish_reason, usage).
    Uses the shared NIM key pool and rate limiter; backs off on 429/5xx."""
    b = uuid.uuid4().hex
    opts = json.dumps({"decoding": {"max_output_tokens": MAX_TOKENS}}).encode()
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"page.png\"\r\n"
            f"Content-Type: image/png\r\n\r\n").encode() + png + \
           (f"\r\n--{b}\r\nContent-Disposition: form-data; name=\"options\"\r\n"
            f"Content-Type: application/json\r\n\r\n").encode() + opts + f"\r\n--{b}--\r\n".encode()
    last = None
    for attempt in range(retries):
        key, limiter = nim.pool().next()
        limiter.wait()
        req = urllib.request.Request(URL, data=body, headers={
            "Authorization": f"Bearer {key}", "Accept": "application/json",
            "Content-Type": f"multipart/form-data; boundary={b}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
            if e.code not in (429, 500, 502, 503, 504):
                raise ParseError(last) from e
        except (urllib.error.URLError, TimeoutError) as e:
            last = repr(e)
        time.sleep(min(2 ** attempt, 30))
    raise ParseError(f"gave up after {retries} tries ({last})")
