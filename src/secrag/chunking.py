"""Split one page of Markdown into chunks that never cross a page boundary.

Each chunk gets a short header (company, filing, year, page). Tables in
10-Ks rarely say the company's name, so without the header a chunk like
"Purchases of PP&E (1,577)" can't be matched to "3M capex 2018".
(Term: contextual chunk headers.)
"""
from dataclasses import dataclass

MAX_CHARS = 3200   # ~800 tokens at ~4 chars per token
OVERLAP_CHARS = 400
MIN_PAGE_CHARS = 40  # cover pages, blank pages: skip


@dataclass
class Chunk:
    doc_name: str
    page: int        # 0-based, same as FinanceBench evidence_page_num
    chunk_idx: int   # position within the page
    header: str
    text: str

    @property
    def embed_text(self) -> str:
        return f"{self.header}\n\n{self.text}"


def make_header(company: str, doc_type: str, period: int | str, page: int) -> str:
    return f"{company} | {doc_type.upper()} | fiscal {period} | page {page + 1}"


def split_page(text: str) -> list[str]:
    """Pack whole lines into windows of <= MAX_CHARS, with a little overlap.

    Splitting on lines keeps table rows intact. A single line longer than the
    window is hard-split.
    """
    text = text.strip()
    if len(text) < MIN_PAGE_CHARS:
        return []
    if len(text) <= MAX_CHARS:
        return [text]

    lines: list[str] = []
    for line in text.splitlines():
        while len(line) > MAX_CHARS:
            lines.append(line[:MAX_CHARS])
            line = line[MAX_CHARS:]
        lines.append(line)

    chunks, current, size = [], [], 0
    for line in lines:
        if size + len(line) + 1 > MAX_CHARS and current:
            chunks.append("\n".join(current))
            # carry the last few lines forward as overlap
            carry, carry_size = [], 0
            for prev in reversed(current):
                if carry_size + len(prev) + 1 > OVERLAP_CHARS:
                    break
                carry.insert(0, prev)
                carry_size += len(prev) + 1
            current, size = carry, carry_size
        current.append(line)
        size += len(line) + 1
    if current:
        chunks.append("\n".join(current))
    return chunks


def chunk_page(doc_name: str, page: int, text: str, company: str, doc_type: str, period) -> list[Chunk]:
    header = make_header(company, doc_type, period, page)
    return [Chunk(doc_name, page, i, header, t) for i, t in enumerate(split_page(text))]
