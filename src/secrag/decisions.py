"""Gemini Decisions API (gemini-decision-1) as a ranker.

One call per question: the shared input holds the question plus all candidate
passages labelled [P1]..[Pn]; one yes/no (`noul`) question per passage asks
whether it contains information needed to answer. Each answer is a probability,
so sorting by it gives the ranking, and the same numbers can later drive
"is there enough evidence?" and "should we abstain?".

Price: $0.10 per 1M input tokens, output free. The shared input is billed
once per call, not once per question.
"""
import os
import time
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

MODEL = "gemini-decision-1"
PRICE_PER_M_INPUT = 0.10

INSTRUCTION = "Does passage [P{i}] contain information needed to answer the question?"


@dataclass
class DecisionRank:
    order: list[int]                 # candidate indices, best first
    probs: dict[int, float]          # candidate index -> P(relevant)
    input_tokens: int = 0
    ms: float = 0.0
    errors: list[str] = field(default_factory=list)

    @property
    def cost(self) -> float:
        return self.input_tokens * PRICE_PER_M_INPUT / 1e6


_client = None


def client():
    global _client
    if _client is None:
        from google import genai

        # Decisions only exists on v1beta; the SDK defaults to v1 and gets a 404.
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options={"api_version": "v1beta"})
    return _client


def build_input(question: str, passages: list[str]) -> str:
    parts = [f"Question: {question}", "", "Passages:"]
    for i, p in enumerate(passages, 1):
        parts += ["", f"[P{i}]", p]
    return "\n".join(parts)


def rank_with_decisions(question: str, passages: list[str], retries: int = 6) -> DecisionRank:
    questions = {f"p{i}": {"type": "noul", "instructions": INSTRUCTION.format(i=i)}
                 for i in range(1, len(passages) + 1)}
    payload = build_input(question, passages)
    errors = []
    for attempt in range(retries):
        t = time.perf_counter()
        try:
            resp = client().decisions.create(model=MODEL, input=payload, questions=questions)
            ms = (time.perf_counter() - t) * 1000
            probs = {int(k[1:]) - 1: float(a.noul) for k, a in resp.answers.items()}
            usage = getattr(resp, "usage", None)
            tokens = int(getattr(usage, "total_input_tokens", 0) or 0) if usage else 0
            order = sorted(range(len(passages)), key=lambda i: probs.get(i, -1.0), reverse=True)
            return DecisionRank(order, probs, tokens, ms, errors)
        except Exception as e:  # 429 / 5xx: back off; a per-minute quota resets within 60 s
            errors.append(str(e)[:200])
            if attempt == retries - 1:
                raise
            time.sleep(60 if "429" in str(e) else min(2 ** attempt, 30))
    raise AssertionError("unreachable")


@dataclass
class Asked:
    probs: dict[str, float]  # question key -> probability of "yes"
    input_tokens: int = 0
    ms: float = 0.0
    errors: list[str] = field(default_factory=list)

    @property
    def cost(self) -> float:
        return self.input_tokens * PRICE_PER_M_INPUT / 1e6


def ask(payload, questions: dict[str, str], retries: int = 6) -> Asked:
    """One Decisions call: shared input (text, or a list of text/image blocks)
    plus several yes/no questions. Returns one probability per question key."""
    qs = {k: {"type": "noul", "instructions": v} for k, v in questions.items()}
    errors = []
    for attempt in range(retries):
        t = time.perf_counter()
        try:
            resp = client().decisions.create(model=MODEL, input=payload, questions=qs)
            usage = getattr(resp, "usage", None)
            tokens = int(getattr(usage, "total_input_tokens", 0) or 0) if usage else 0
            return Asked({k: float(a.noul) for k, a in resp.answers.items()}, tokens,
                         (time.perf_counter() - t) * 1000, errors)
        except Exception as e:  # 429 / 5xx: back off
            errors.append(str(e)[:200])
            if attempt == retries - 1:
                raise
            time.sleep(60 if "429" in str(e) else min(2 ** attempt, 30))
    raise AssertionError("unreachable")


# ---------------------------------------------------------------------------
# Sufficiency gate (locked 2026-11-24): one yes/no about the whole top-5 set.
# Dev test: AUROC 0.94; at 0.7 it wrongly said "enough" on 2/51 and asked for
# an unneeded retry on 14/51. Cut-off chosen by the user.
# ---------------------------------------------------------------------------
SUFFICIENCY_THRESHOLD = 0.7
SUFFICIENCY_INSTRUCTION = (
    "Do these passages, taken together, contain the information needed to answer the "
    "question? Answer yes only if the question could be fully answered from them alone.")


@dataclass
class Sufficiency:
    prob: float
    enough: bool
    input_tokens: int = 0
    ms: float = 0.0

    @property
    def cost(self) -> float:
        return self.input_tokens * PRICE_PER_M_INPUT / 1e6


def check_sufficiency(question: str, passages: list[str],
                      threshold: float = SUFFICIENCY_THRESHOLD, retries: int = 6) -> Sufficiency:
    """Ask once whether the passages together are enough to answer."""
    payload = build_input(question, passages)
    for attempt in range(retries):
        t = time.perf_counter()
        try:
            resp = client().decisions.create(model=MODEL, input=payload, questions={
                "enough": {"type": "noul", "instructions": SUFFICIENCY_INSTRUCTION}})
            prob = float(resp.answers["enough"].noul)
            usage = getattr(resp, "usage", None)
            tokens = int(getattr(usage, "total_input_tokens", 0) or 0) if usage else 0
            return Sufficiency(prob, prob >= threshold, tokens, (time.perf_counter() - t) * 1000)
        except Exception as e:
            if attempt == retries - 1:
                raise
            time.sleep(60 if "429" in str(e) else min(2 ** attempt, 30))
    raise AssertionError("unreachable")
