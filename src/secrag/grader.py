"""LLM-as-judge answer grader for FinanceBench answers.

Marks each agent answer as "correct", "incorrect", or "abstained" against the
gold answer. Never uses Gemini (D2/D3 use Gemini) or the writer model
(nemotron-3.5-super-vl-120b-a12b).

Two candidate NIM graders:
  - ultra: nvidia/nemotron-3-ultra-550b-a55b
  - kimi:  moonshotai/kimi-k3.1-pro
"""
import json
import re
import time
from dataclasses import dataclass

from secrag import nim, prices

GRADER_MODELS = {
    "ultra": "nvidia/nemotron-3-ultra-550b-a55b",
    "kimi": "moonshotai/kimi-k3.1-pro",
}

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["correct", "incorrect"]},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}

# Prompt uses invented examples only (no FinanceBench companies, figures, or answers).
PROMPT = """You are grading an AI assistant's answer to a financial-filing question against the gold reference answer.

Rules:
1. Mark "correct" if the assistant's answer gives the same factual conclusion and equivalent numeric values as the gold answer.
2. Allow standard rounding and unit conversions (e.g., $1,616M vs $1,615.9M vs $1.6B; 5.11% vs 5.1%; (12%) vs -12%).
3. If the question is a Yes/No question (e.g., "Did X increase?", "Is Y healthy?"), the assistant's Yes/No conclusion MUST match the gold answer. If it gives the opposite conclusion or refuses to take a side, mark "incorrect" even if some numbers match.
4. Extra supporting explanation or exact cited numbers do NOT make an answer wrong as long as they are consistent with the gold answer.
5. If the assistant's answer is missing the requested figure, gives a substantially different number, or reaches a different conclusion, mark "incorrect".

Example (invented):
Question: Did Acme Corp's operating margin improve in FY2022?
Gold answer: Yes, operating margin rose from 14.2% to 15.8%.
Assistant answer: Yes. Acme Corp's operating margin increased by 1.6 percentage points to 15.8% in FY2022.
-> {{"verdict": "correct", "reason": "Matches Yes conclusion and 15.8% figure."}}

Now grade this item. Reply with JSON only: {{"verdict": "correct" | "incorrect", "reason": "<one short sentence>"}}.

Question: {question}
Gold answer: {gold_answer}
Assistant answer: {agent_answer}"""


@dataclass
class GradeResult:
    verdict: str       # "correct" | "incorrect" | "abstained"
    reason: str
    model: str | None
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    ms: float = 0.0
    raw_text: str = ""


def parse_verdict(text: str) -> tuple[str, str]:
    """Extract (verdict, reason) from model output, tolerating markdown fences."""
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            v = str(obj.get("verdict", "")).strip().lower()
            if v in ("correct", "incorrect"):
                return v, str(obj.get("reason", "")).strip()
        except json.JSONDecodeError:
            pass
    low = text.lower()
    if '"incorrect"' in low or re.search(r"\bincorrect\b", low):
        return "incorrect", text.strip()[:200]
    if '"correct"' in low or re.search(r"\bcorrect\b", low):
        return "correct", text.strip()[:200]
    return "incorrect", f"unparseable grader reply: {text.strip()[:160]}"


def grade(question: str, gold_answer: str, agent_answer: str, outcome: str,
          model: str = GRADER_MODELS["ultra"], post_fn=nim.post) -> GradeResult:
    """Grade one answer. Abstentions are marked 'abstained' with zero model calls."""
    if outcome == "abstained" or not (agent_answer or "").strip():
        return GradeResult(verdict="abstained", reason="agent abstained", model=None)

    prompt = PROMPT.format(
        question=question,
        gold_answer=gold_answer,
        agent_answer=agent_answer,
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 250,
        "temperature": 0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "grade", "schema": SCHEMA, "strict": True},
        },
    }
    if model.startswith("nvidia/nemotron"):
        payload["chat_template_kwargs"] = {"enable_thinking": False}

    t = time.perf_counter()
    d = post_fn("/chat/completions", payload, timeout=120)
    ms = (time.perf_counter() - t) * 1000
    usage = d.get("usage") or {}
    tin = usage.get("prompt_tokens", 0)
    tout = usage.get("completion_tokens", 0)
    text = d["choices"][0]["message"].get("content") or ""
    verdict, reason = parse_verdict(text)
    return GradeResult(
        verdict=verdict,
        reason=reason,
        model=model,
        tokens_in=tin,
        tokens_out=tout,
        cost=prices.cost(model, tin, tout),
        ms=ms,
        raw_text=text[:1000],
    )


def agreement(human: list[str], judge: list[str]) -> dict:
    """Compute agreement % and Cohen's kappa over binary labels ('correct'/'incorrect')."""
    if len(human) != len(judge) or not human:
        raise ValueError("human and judge lists must be non-empty and equal length")
    n = len(human)
    agree = sum(h == j for h, j in zip(human, judge))
    po = agree / n
    labels = sorted(set(human) | set(judge))
    pe = sum((human.count(lbl) / n) * (judge.count(lbl) / n) for lbl in labels)
    kappa = 1.0 if pe == 1.0 else (po - pe) / (1.0 - pe)
    return {"n": n, "agree": agree, "agreement_pct": po * 100.0, "kappa": kappa}
