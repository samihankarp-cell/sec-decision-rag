"""Swappable decider configs (D0-D4) and Gemini Flash judge (D2).

Configs share the exact same retrieval candidates and writer; only the decision
points (ranking, sufficiency gate, fact check) change:
  D0: search order, no gate, no fact check (never abstains)
  D1: Nemotron reranker, no gate, no fact check (never abstains)
  D2: Gemini Flash judge for ranking, gate, and fact check
  D3: Decisions API for ranking, gate, and fact check
  D4: Nemotron reranker + Decisions gate and fact check
"""
import base64
import json
import os
import re
import time
from dataclasses import dataclass, field

from dotenv import load_dotenv

from secrag import decisions, prices

load_dotenv()

FLASH_MODEL = "gemini-3.8-flash"


@dataclass(frozen=True)
class DeciderConfig:
    name: str
    ranker: str          # "none" | "nemotron" | "flash" | "decisions"
    gated: bool
    judge: str           # "none" | "flash" | "decisions"
    enough_threshold: float = 0.7
    drop_below: float = 0.2
    fact_threshold: float = 0.5


CONFIGS: dict[str, DeciderConfig] = {
    "D0": DeciderConfig("D0", ranker="none", gated=False, judge="none"),
    "D1": DeciderConfig("D1", ranker="nemotron", gated=False, judge="none"),
    "D2": DeciderConfig("D2", ranker="flash", gated=True, judge="flash"),
    "D3": DeciderConfig("D3", ranker="decisions", gated=True, judge="decisions"),
    "D4": DeciderConfig("D4", ranker="nemotron", gated=True, judge="decisions"),
}


def get_config(cfg: "str | DeciderConfig") -> DeciderConfig:
    return CONFIGS[cfg] if isinstance(cfg, str) else cfg


@dataclass
class FlashAsked:
    probs: dict[str, float]
    input_tokens: int = 0
    tokens_out: int = 0
    ms: float = 0.0
    errors: list[str] = field(default_factory=list)
    model: str = FLASH_MODEL

    @property
    def cost(self) -> float:
        return prices.cost(self.model, self.input_tokens, self.tokens_out)


@dataclass
class FlashRank:
    order: list[int]
    probs: dict[int, float]
    input_tokens: int = 0
    tokens_out: int = 0
    ms: float = 0.0
    errors: list[str] = field(default_factory=list)
    model: str = FLASH_MODEL

    @property
    def cost(self) -> float:
        return prices.cost(self.model, self.input_tokens, self.tokens_out)


_flash_client = None


def _client():
    global _flash_client
    if _flash_client is None:
        from google import genai
        _flash_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _flash_client


def _parse_scores(text: str, keys: list[str]) -> tuple[dict[str, float], list[str]]:
    """Parse JSON {key: 0..100} into {key: 0.0..1.0}. Handles malformed replies."""
    errors = []
    m = re.search(r"\{.*\}", text or "", re.S)
    raw = {}
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                raw = obj.get("scores", obj) if isinstance(obj.get("scores"), dict) else obj
        except json.JSONDecodeError as e:
            errors.append(f"json parse error: {e}")
    else:
        errors.append("no json object in flash reply")

    probs: dict[str, float] = {}
    for k in keys:
        val = raw.get(k)
        if isinstance(val, bool):
            probs[k] = 1.0 if val else 0.0
        elif isinstance(val, (int, float)):
            v = float(val)
            probs[k] = max(0.0, min(1.0, v / 100.0 if v > 1.0 else v))
        elif isinstance(val, str):
            s = val.strip().lower()
            if s in ("yes", "true"):
                probs[k] = 1.0
            elif s in ("no", "false"):
                probs[k] = 0.0
            else:
                try:
                    v = float(s.rstrip("%"))
                    probs[k] = max(0.0, min(1.0, v / 100.0 if v > 1.0 else v))
                except ValueError:
                    probs[k] = 0.0
                    errors.append(f"bad score for {k}: {val!r}")
        else:
            probs[k] = 0.0
            if val is not None:
                errors.append(f"unexpected type for {k}: {type(val).__name__}")
    return probs, errors


def _to_parts(payload, suffix: str) -> list:
    from google.genai import types
    if isinstance(payload, str):
        return [payload + "\n\n" + suffix]
    parts = []
    for item in payload:
        if item.get("type") == "text":
            parts.append(item["text"])
        elif item.get("type") == "image":
            parts.append(types.Part.from_bytes(
                data=base64.b64decode(item["data"]),
                mime_type=item.get("mime_type", "image/png"),
            ))
    parts.append("\n\n" + suffix)
    return parts


def _call_flash(parts: list, model: str = FLASH_MODEL, retries: int = 5) -> tuple[str, int, int, float, list[str]]:
    from google.genai import types
    cfg = types.GenerateContentConfig(
        temperature=0.0,
        response_mime_type="application/json",
        thinking_config=types.ThinkingConfig(thinking_budget=0),
    )
    errors = []
    for attempt in range(retries):
        t = time.perf_counter()
        try:
            resp = _client().models.generate_content(model=model, contents=parts, config=cfg)
            ms = (time.perf_counter() - t) * 1000
            usage = getattr(resp, "usage_metadata", None)
            tin = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
            tout = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
            return resp.text or "", tin, tout, ms, errors
        except Exception as e:
            errors.append(str(e)[:200])
            code = getattr(e, "code", None)
            if code in (400, 401, 403, 404) or attempt == retries - 1:
                raise
            time.sleep(30 if "429" in str(e) else min(2 ** attempt, 20))
    raise AssertionError("unreachable")


def flash_ask(payload, questions: dict[str, str], model: str = FLASH_MODEL,
              call_fn=_call_flash) -> FlashAsked:
    """Drop-in replacement for decisions.ask using Gemini Flash (0-100 confidence)."""
    q_lines = "\n".join(f'  "{k}": {v}' for k, v in questions.items())
    suffix = (
        "Answer each yes/no question below with an integer confidence from 0 (definitely no) "
        "to 100 (definitely yes). Reply with a JSON object mapping each key to its integer 0-100:\n"
        + q_lines
    )
    parts = _to_parts(payload, suffix)
    text, tin, tout, ms, errs = call_fn(parts, model=model)
    probs, perrs = _parse_scores(text, list(questions))
    return FlashAsked(probs, tin, tout, ms, errs + perrs, model=model)


def rank_with_flash(question: str, passages: list[str], model: str = FLASH_MODEL,
                    call_fn=_call_flash) -> FlashRank:
    """Rank candidate passages [P1]..[Pn] using Gemini Flash (0-100 relevance)."""
    payload = decisions.build_input(question, passages)
    keys = [f"p{i}" for i in range(1, len(passages) + 1)]
    suffix = (
        f"Score each passage [P1]..[P{len(passages)}] from 0 (not relevant) to 100 "
        "(contains information needed to answer the question). "
        'Reply with JSON only: {"p1": <0-100>, ...}.'
    )
    text, tin, tout, ms, errs = call_fn([payload + "\n\n" + suffix], model=model)
    raw_probs, perrs = _parse_scores(text, keys)
    probs = {i: raw_probs.get(f"p{i + 1}", 0.0) for i in range(len(passages))}
    order = sorted(range(len(passages)), key=lambda i: probs.get(i, -1.0), reverse=True)
    return FlashRank(order, probs, tin, tout, ms, errs + perrs, model=model)
