"""The widening-rounds gate (user's design, 2026-11-24).

Round 1 reads reranked pages 1-5. Each round is ONE Decisions call with:
  - one yes/no per NEW page: "does this page have information needed?"
  - one yes/no for the whole set: "taken together, enough to answer?"
"Enough" at 0.7+ ends the gate. Otherwise pages scoring under 0.2 are dropped,
the rest are carried, and the next 5 reranked pages join. Stops after rank 20
(top 20 = top 50 = 98% on dev). Carried pages are never re-scored, so a
needed page can't be pushed out by a better one.
(Term: adaptive retrieval, progressive context expansion.)

Labels: a page keeps the label of its rerank position for the whole run
([P6] is always rerank #6), so the writer and the trace use the same names.
"""
from dataclasses import dataclass, field
from typing import Callable

from secrag import decisions

ENOUGH_THRESHOLD = 0.7    # locked 2026-11-24 (AUROC 0.94 on dev)
DROP_BELOW = 0.2          # locked 2026-11-24 (0 gold pages lost on dev)
ROUND_SIZE = 5
MAX_RANK = 20
WRITER_CAP = 10           # locked 2026-11-24

PAGE_Q = "Does passage [{label}] contain information needed to answer the question?"
ENOUGH_Q = decisions.SUFFICIENCY_INSTRUCTION


@dataclass
class Page:
    label: str        # "P6" = rerank position 6
    hit: object       # retrieve.Hit
    score: float | None = None

    def block(self) -> str:
        return f"[{self.label}]\n{self.hit.header}\n\n{self.hit.text}"


@dataclass
class RoundLog:
    round: int
    sent: list[str]                 # labels in this call
    new_scores: dict[str, float]
    dropped: list[str]
    enough: float
    input_tokens: int
    cost: float
    ms: float


@dataclass
class GateResult:
    enough: bool
    kept: list[Page]
    rounds: list[RoundLog] = field(default_factory=list)
    next_rank: int = 0              # first rerank position not yet read

    @property
    def cost(self) -> float:
        return sum(r.cost for r in self.rounds)


def build_payload(question: str, pages: list[Page]) -> str:
    return "\n".join([f"Question: {question}", "", "Passages:"] + ["\n" + p.block() for p in pages])


def carry(kept: list[Page], new: list[Page], drop_below: float = DROP_BELOW) -> tuple[list[Page], list[str]]:
    """Keep carried pages as they are; keep new pages unless they scored under
    the drop cut-off. A low score is a trustworthy "no"; a high one is a
    generous "yes", so we only throw out what we're sure about."""
    dropped = [p.label for p in new if p.score is not None and p.score < drop_below]
    return kept + [p for p in new if p.label not in dropped], dropped


def run_gate(question: str, hits: list, start_rank: int = 0, label_offset: int = 0,
             ask: Callable = decisions.ask, max_rank: int = MAX_RANK,
             carried: list[Page] | None = None,
             enough_threshold: float = ENOUGH_THRESHOLD,
             drop_below: float = DROP_BELOW) -> GateResult:
    """hits: reranked list. start_rank / label_offset let a query retry run the
    same gate on a fresh list without clashing labels. carried: pages kept by
    an earlier pass; they join every round and are never re-scored (3M dev
    run: the retry started empty and lost a page scored 0.94)."""
    kept: list[Page] = list(carried or [])
    result = GateResult(False, kept)
    rank = start_rank
    rnd = 0
    while rank < min(max_rank, len(hits)):
        rnd += 1
        new = [Page(f"P{label_offset + i + 1}", hits[i]) for i in range(rank, min(rank + ROUND_SIZE, len(hits)))]
        rank += len(new)
        sent = kept + new
        questions = {f"page_{p.label}": PAGE_Q.format(label=p.label) for p in new}
        questions["enough"] = ENOUGH_Q
        a = ask(build_payload(question, sent), questions)
        for p in new:
            p.score = a.probs.get(f"page_{p.label}")
        enough = a.probs.get("enough", 0.0)
        kept, dropped = carry(kept, new, drop_below=drop_below)
        result.rounds.append(RoundLog(rnd, [p.label for p in sent],
                                      {p.label: p.score for p in new}, dropped,
                                      enough, a.input_tokens, a.cost, a.ms))
        result.kept, result.next_rank = kept, rank
        if enough >= enough_threshold:
            result.enough = True
            break
    return result


def writer_pages(kept: list[Page], cap: int = WRITER_CAP) -> list[Page]:
    """Plain Python, no model: best Decisions page score first, top `cap`.
    Models pay most attention to the start of their input ("lost in the middle")."""
    return sorted(kept, key=lambda p: p.score if p.score is not None else -1.0, reverse=True)[:cap]
