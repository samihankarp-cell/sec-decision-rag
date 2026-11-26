"""Answer writer (Nemotron 3.5 Super on NIM) with deterministic checks.

Writer choice (user, 2026-11-24): Nemotron Super. Mistral Large 4 was
dropped after a dev trial: 2-12 minutes per answer on NIM, replies that
could not be parsed, and ~15x Super's list price.

The writer returns a fixed JSON shape (structured output):
  facts         numbers it states directly (lookups): value, unit, page, quote
  calculations  zero or more tool calls, each with an id (c1, c2, ...). Each
                tool INPUT carries its own number: value, unit, page, quote
                (structured inputs, user's design 2026-11-25), so there are no
                separate names to mismatch.
  answer        the final text. A lookup number is written directly; a
                computed value is written as its placeholder, e.g. {c1}.
  claims        short factual claims, each with the page labels that back it

Plain Python checks before any model sees it again (free, exact):
  - every page label is one the writer was given (it can't invent pages)
  - every quote really appears on its page, and every value in its quote
  - every tool runs (known tool, exactly its inputs, no divide by zero)
  - every placeholder is filled; no {...} survives into the answer
  - every looked-up fact's number appears in the answer
  - a yes/no question's answer starts with Yes or No
Failures go back to the writer once, with the reasons. (Terms: grounded
extraction, citation verification, deterministic checks before model checks.)

Root causes these fix (dev trial, 2026-11-24): a lookup answer of
"{result} USD millions" (the prompt said to always use {result}); an
invented "{net_trade_receivables_2020}" placeholder that went unchecked; a
formula naming `revenue` when the number was `revenue_2022`; a bare
"0.1 percentage points" for a yes/no question; one tool call per answer
couldn't express "margin 2021 vs margin 2022".
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from secrag import formulas, nim, prices

WRITER_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
WRITERS = {"super": WRITER_MODEL, "gpt-5.4-mini": "gpt-5.4-mini"}

_NUMBER = {"value": {"type": "number"}, "unit": {"type": "string"},
           "page": {"type": "string"}, "quote": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {
        "can_answer": {"type": "boolean"},
        "facts": {"type": "array", "items": {
            "type": "object", "properties": _NUMBER,
            "required": list(_NUMBER), "additionalProperties": False}},
        "calculations": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "tool": {"type": "string"},
                "formula": {"type": ["string", "null"]},
                "unit": {"type": ["string", "null"]},
                "inputs": {"type": "array", "items": {
                    "type": "object", "properties": {"param": {"type": "string"}, **_NUMBER},
                    "required": ["param", *_NUMBER], "additionalProperties": False}},
            },
            "required": ["id", "tool", "formula", "unit", "inputs"], "additionalProperties": False}},
        "answer": {"type": "string"},
        "claims": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "pages": {"type": "array", "items": {"type": "string"}}},
            "required": ["text", "pages"], "additionalProperties": False}},
    },
    "required": ["can_answer", "facts", "calculations", "answer", "claims"],
    "additionalProperties": False,
}

PROMPT = """You answer a question about SEC filings using ONLY the passages below.
Each passage starts with a label like [P6] and a header (company | filing | fiscal year | page).

Numbers. Every number you use comes from a passage and is recorded with:
  "value" the number as printed, where brackets mean negative: for "(1,749)" write -1749
  (exception: a cash-flow line for money paid out, e.g. purchases of property or dividends
  paid, is an amount spent, so write it positive: 1749), "unit" including the scale the
  table or page states (e.g. "USD millions", "USD thousands", "%", "shares"), "page" the
  passage label (e.g. "P6"), and "quote" copied character for character from that passage,
  containing the number as printed (include its row label, e.g. "Total widgets sold 4,250").

1. Looking a number up (no maths): put it in "facts" and write the number itself in the
   answer, e.g. "$4,250 million". Do not use any placeholder for it.
2. Any arithmetic, even a subtraction: never do it yourself. Add an entry to "calculations":
   - "id": c1, c2, ... in order.
   - "tool": a tool from the formula library below, or "calculator".
   - "inputs": one entry per tool input. "param" is the input's name, and the entry holds
     the number itself (value, unit, page, quote). A library tool takes exactly the inputs
     listed for it.
   - A tool's inputs may appear in a filing under a different but equivalent name; match
     them by meaning, not by exact wording.
   - "calculator": use it when no library tool fits OR the question gives its own formula
     (the question's definition always wins). Give a "formula" over the input names, e.g.
     "capex / revenue * 100", and the result's "unit", e.g. "%", "percentage points",
     "USD millions", "x". For a library tool set "formula" and "unit" to null.
   - Comparisons need one calculation per side, e.g. c1 = gross margin FY2021,
     c2 = gross margin FY2022.
   - To use an earlier result as an input (e.g. an average from c1 feeding a turnover in
     c2), set that input's "page" to the earlier id ("c1"), "quote" to "" and "value" to 0.
     Python puts in c1's exact result. Only calculation inputs may do this, and only with
     the id of an earlier calculation.
   - A "calculator" formula may also use an earlier result by its id, e.g.
     "(c1 + c2 + c3) / 3" or "average(c1, c2)". Write ids without braces in formulas.
     Any other number in a formula must be one of its inputs (except constants like
     100 or 365).
   - In the answer, write the placeholder {{c1}}, {{c2}}, ... where each computed value goes,
     with no unit after it: Python fills in the value and its unit. These are the only
     placeholders allowed.
3. The answer. Start with the direct answer, then the numbers behind it with their periods.
   - Yes/no questions start with "Yes" or "No", e.g.
     "Yes. Widget margin rose from 11.2% in FY2020 to 12.5% in FY2021."
   - If the question asks whether a metric is useful for this company and it isn't, start
     with "No" and say why.
   - If the passages show that the thing asked about did not happen or does not exist (no
     acquisitions, no such securities, nothing reported for a period), that is an answer:
     set "can_answer" to true, start with "No" or "None", and say what in the passages shows
     it. If only some of the periods asked about have it, answer for each period.
   - Amounts: state the unit and scale, e.g. "$4,250 million".
4. "claims": the short facts your answer relies on, each with the labels that back it.
5. If the passages don't contain what's needed, set "can_answer" to false and say what is
   missing in "answer".

Formula library:
{menu}

Question: {question}

Passages:
{passages}"""

YES_NO_START = re.compile(r"^\s*(did|does|do|is|are|was|were|has|have|had|can|could|will|would|should)\b", re.I)
PLACEHOLDER = re.compile(r"\{[^{}]*\}")


@dataclass
class Written:
    ok: bool
    answer: str
    raw: dict
    checks: list[str]                       # problems found (empty = all passed)
    tool_results: list = field(default_factory=list)   # formulas.ToolResult, one per calculation
    calls: list[dict] = field(default_factory=list)    # one per model call, for the trace

    @property
    def cost(self) -> float:
        return sum(c["cost"] for c in self.calls)


_MARKUP = re.compile(r"<[^>]+>|[|*]")


def _norm(s: str) -> str:
    """Compare text ignoring spaces, commas, $ and the Markdown table markup
    the PDF parser adds (| ** <br>)."""
    return re.sub(r"[\s,$]", "", _MARKUP.sub(" ", s)).lower()


QUOTE_WINDOW = 300   # normalized characters a quote's pieces may spread over

_ESCAPE = re.compile(r"\\+u([0-9a-fA-F]{4})")
_GAP = re.compile(r"\.{3,}|…")


def _clean_quote(quote: str) -> str:
    """Undo two harmless habits of the writer (dev v2 run, 2026-11-25):
    JSON escapes copied as text ("\\u003c/sup\\u003e" for "</sup>"), and
    "..." to mark skipped table cells. A gap only splits the quote into
    pieces; the pieces must still be on the page, in order, close together."""
    quote = _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), quote)
    return _GAP.sub(" ", quote)


def quote_on_page(quote: str, page: str) -> bool:
    """True if the quote is on the page: either as one run of text, or as its
    pieces in the same order within a short window. The second form allows a
    row label several table cells before its number (wide tables print the
    current year's columns between them)."""
    quote = _clean_quote(quote)
    q, p = _norm(quote), _norm(page)
    if not q:
        return False
    if q in p:
        return True
    pieces = [_norm(t) for t in _MARKUP.sub(" ", quote).split()]
    pieces = [t for t in pieces if t]
    start = 0
    while True:
        first = p.find(pieces[0], start)
        if first < 0:
            return False
        pos, ok = first + len(pieces[0]), True
        for t in pieces[1:]:
            nxt = p.find(t, pos)
            if nxt < 0 or nxt + len(t) - first > QUOTE_WINDOW:
                ok = False
                break
            pos = nxt + len(t)
        if ok:
            return True
        start = first + 1


def _value_forms(v: float) -> list[str]:
    a = abs(v)
    forms = {f"{a:.10f}".rstrip("0").rstrip(".")}
    if a == int(a):
        forms.add(str(int(a)))
    return [_norm(f) for f in forms]


def _answer_forms(v: float) -> list[str]:
    """How a looked-up number may legitimately appear in the answer: as
    printed, or rounded to 0-2 decimals ("1,615.9" -> "1,616")."""
    a = abs(v)
    forms = set(_value_forms(a))
    for d in (0, 1, 2):
        forms.add(_norm(f"{round(a, d):.{d}f}"))
    return list(forms)


SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_SCALE_RE = re.compile(r"\b(thousand|million|billion|trillion)s?\b", re.I)


def _scaled_forms(value: float, unit: str, text: str) -> list[str]:
    """Forms of `value` (in `unit`) re-expressed in each scale word the text
    uses: 308,000 "USD millions" next to "$308 billion" -> "308". Lets the
    writer put all numbers on one scale without failing the quote check."""
    m = _SCALE_RE.search(unit or "")
    unit_scale = SCALES[m.group(1).lower()] if m else 1.0
    forms = []
    for word in {w.lower() for w in _SCALE_RE.findall(text)}:
        printed = abs(value) * unit_scale / SCALES[word]
        forms += _answer_forms(printed)
    return forms


def _appears(value: float, unit: str, text: str, rounded: bool = False) -> bool:
    forms = (_answer_forms(value) if rounded else _value_forms(value)) + _scaled_forms(value, unit, text)
    t = _norm(text)
    return any(f in t for f in forms)


_REF = re.compile(r"^c\d+$")


def is_ref(inp: dict) -> bool:
    """A calculation input that takes an earlier calculation's result
    ("page": "c1") instead of a number from a passage (v2, 2026-11-25)."""
    return bool(_REF.match(str(inp.get("page", "")).strip()))


def all_numbers(raw: dict) -> list[dict]:
    """Every number the writer took from a passage: facts plus every tool input
    that isn't a reference to an earlier calculation, with a name."""
    out = [dict(f, name=f"fact_{i}") for i, f in enumerate(raw.get("facts", []), 1)]
    for c in raw.get("calculations", []):
        for inp in c.get("inputs", []):
            if not is_ref(inp):
                out.append(dict(inp, name=f"{c.get('id', '?')}.{inp.get('param', '?')}"))
    return out


def check(raw: dict, pages: dict[str, str]) -> list[str]:
    """pages: label -> passage text. Returns a list of problems."""
    problems = []
    earlier: list[str] = []
    for c in raw.get("calculations", []):
        for inp in c.get("inputs", []):
            if is_ref(inp) and inp["page"].strip() not in earlier:
                problems.append(f"{c.get('id', '?')}.{inp.get('param', '?')}: {inp['page'].strip()!r} is not "
                                f"an earlier calculation; refer only to the id of an earlier one")
        earlier.append(c.get("id"))
    for n in all_numbers(raw):
        name, label, quote = n["name"], n.get("page", ""), n.get("quote", "")
        if label not in pages:
            problems.append(f"{name}: page {label!r} is not one of the passages given")
            continue
        if not quote or not quote_on_page(quote, pages[label]):
            problems.append(f"{name}: the quote is not on {label}: {quote[:80]!r}")
            continue
        if not _appears(float(n.get("value", 0)), n.get("unit", ""), quote):
            problems.append(f"{name}: value {n.get('value')} does not appear in its quote")
    ids = [c.get("id") for c in raw.get("calculations", [])]
    if len(ids) != len(set(ids)):
        problems.append(f"calculation ids must be unique: {ids}")
    for c in raw.get("claims", []):
        bad = [p for p in c.get("pages", []) if p not in pages]
        if bad:
            problems.append(f"claim cites unknown pages {bad}: {c.get('text', '')[:60]!r}")
    return problems


def format_result(value: float, unit: str, decimals: int | None = None) -> str:
    """decimals: what the question asked for ("round to one decimal place");
    None keeps the defaults."""
    unit = (unit or "").strip()
    d = 2 if decimals is None else decimals
    if unit == "%":
        return f"{value:,.{d}f}%"
    if unit == "days":
        return f"{value:,.{1 if decimals is None else d}f} days"
    if unit in ("x", ""):
        return f"{value:,.{d}f}"
    if unit == "same":
        text = f"{value:,.{d}f}"
        return text.rstrip("0").rstrip(".") if decimals is None else text
    return f"{value:,.{d}f} {unit}"


def _unit_tail(unit: str) -> str:
    """The unit text format_result puts after the number."""
    unit = (unit or "").strip()
    return "" if unit in ("x", "", "same") else unit


_WORD_DECIMALS = {"zero": 0, "no": 0, "one": 1, "two": 2, "three": 3, "four": 4}
# up to three words between "round" and "to": "Round your answer to two decimal
# places" was missed on dev v4 (Corning DPO 63.9 vs 63.86), 2026-11-26
_ROUND_RE = re.compile(r"round(?:ed|ing)?\s+(?:[a-z]+\s+){0,3}?to\s+(?:the\s+nearest\s+)?"
                       r"(\d|zero|no|one|two|three|four)\s+decimal", re.I)
_WHOLE_RE = re.compile(r"(nearest|to\s+a)\s+(whole\s+number|integer)", re.I)


def question_decimals(question: str) -> int | None:
    """Decimal places the question asks for, or None if it doesn't say."""
    m = _ROUND_RE.search(question or "")
    if m:
        w = m.group(1).lower()
        return int(w) if w.isdigit() else _WORD_DECIMALS[w]
    return 0 if _WHOLE_RE.search(question or "") else None


def _fill(answer: str, cid: str, text: str, unit: str) -> str:
    """Put a result into its placeholder, swallowing a unit the writer also
    typed after it ("{c1}%" would otherwise print "5.11%%")."""
    tail = _unit_tail(unit)
    pat = re.escape("{" + cid + "}")
    if tail:
        alts = [re.escape(tail)] + (["percent\\b"] if tail == "%" else [])
        pat += r"(?:\s*(?:" + "|".join(alts) + "))?"
    return re.sub(pat, lambda _: text, answer)


def _unit_for(result: formulas.ToolResult, calc: dict, ref_units: dict | None = None) -> str:
    """A library tool's unit is fixed; "same" means the inputs' unit (an input
    that refers to an earlier calculation has that calculation's unit)."""
    if result.tool == "calculator":
        return result.unit
    if result.unit == "same":
        ref_units = ref_units or {}
        units = {ref_units.get(i["page"].strip(), "") if is_ref(i) else i.get("unit", "")
                 for i in calc.get("inputs", [])}
        return units.pop() if len(units) == 1 else "same"
    return result.unit


# Numbers a formula may contain without being a checked input: scale and
# calendar constants. Any other number must be one of the calculation's
# checked inputs, so nothing reaches the maths without a quote (2026-11-26).
FORMULA_CONSTANTS = {0.0, 1.0, 2.0, 3.0, 4.0, 12.0, 100.0, 360.0, 365.0, 1000.0}
_FORMULA_ID = re.compile(r"\{\s*(c\d+)\s*\}")


def _prepare_formula(formula: str, calc: dict, earlier: list, by_id: dict) -> tuple[str, dict, list[str]]:
    """Calculator formulas may name an earlier result: "(c1 + c2 + c3) / 3",
    also written "{c1}" (the writer's habit on dev, 2026-11-26). Returns the
    formula without braces, the earlier results it uses, and any problems."""
    import ast
    formula = _FORMULA_ID.sub(r"\1", formula)
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError:
        return formula, {}, []                     # the calculator reports it
    params = {i.get("param") for i in calc.get("inputs", [])}
    extra, errs = {}, []
    for name in sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}):
        if name in params or not _REF.match(name):
            continue
        if name not in earlier:
            errs.append(f"the formula uses {name!r}, which is not an earlier calculation")
        elif name not in by_id:
            errs.append(f"needs the result of [{name!r}], which did not run")
        else:
            extra[name] = by_id[name]
    checked = [abs(float(i.get("value", 0))) for i in calc.get("inputs", []) if not is_ref(i)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool):
            v = abs(float(node.value))
            if v not in FORMULA_CONSTANTS and not any(abs(v - x) < 1e-9 for x in checked):
                errs.append(f"the number {node.value:g} in the formula is not a checked input; "
                            f"add it as an input with its page and quote")
    return formula, extra, errs


def finish(raw: dict, pages: dict[str, str], question: str = "") -> tuple[str, list[str], list]:
    """Run the checks and the tools; fill placeholders into the answer."""
    if not raw:
        return "", ["the reply was not valid JSON in the required format"], []
    problems = check(raw, pages)
    results, filled, by_id, units = [], {}, {}, {}
    decimals = question_decimals(question)
    if not problems:
        for c in raw.get("calculations", []):
            missing = [i["page"].strip() for i in c.get("inputs", []) if is_ref(i) and i["page"].strip() not in by_id]
            if missing:
                problems.append(f"calculation {c.get('id')}: needs the result of {missing}, which did not run")
                continue
            inputs = {i["param"]: by_id[i["page"].strip()] if is_ref(i) else float(i["value"])
                      for i in c.get("inputs", [])}
            formula = c.get("formula")
            if c.get("tool") == "calculator" and formula:
                earlier = [x.get("id") for x in raw["calculations"][:raw["calculations"].index(c)]]
                formula, extra, errs = _prepare_formula(formula, c, earlier, by_id)
                if errs:
                    problems += [f"calculation {c.get('id')}: {e}" for e in errs]
                    continue
                inputs.update(extra)
            try:
                r = formulas.run_tool(c["tool"], inputs, formula, c.get("unit"))
            except formulas.ToolError as e:
                problems.append(f"calculation {c.get('id')}: {e}")
                continue
            results.append(r)
            unit = _unit_for(r, c, units)
            by_id[c["id"]], units[c["id"]] = r.value, unit
            filled[c["id"]] = (format_result(r.value, unit, decimals), unit)
    written = raw.get("answer", "")
    answer = written
    for cid, (text, unit) in filled.items():
        answer = _fill(answer, cid, text, unit)
    if not raw.get("can_answer"):
        return answer, problems, results
    left = PLACEHOLDER.findall(answer)
    if left:
        problems.append(f"unfilled placeholder(s) {left}: write looked-up numbers directly, and use "
                        f"{{c1}}, {{c2}}... only for ids in \"calculations\"")
    # Number rule (v2, user's call 2026-11-25): an answer built on numbers must
    # state at least one of them; a plain text answer needs none. Extra facts
    # listed as comparison evidence no longer sink a correct answer.
    numbers = [n for n in all_numbers(raw)]
    if numbers or raw.get("calculations"):
        shows_result = any("{" + cid + "}" in written for cid in filled)
        shows_number = any(_appears(float(n.get("value", 0)), n.get("unit", ""), answer, rounded=True)
                           for n in numbers)
        if not (shows_result or shows_number):
            vals = ", ".join(f"{float(n.get('value', 0)):g}" for n in numbers[:5])
            problems.append(f"the answer states none of the numbers it relies on ({vals}): write the "
                            f"looked-up number, or the {{c1}} result, in the answer")
    if YES_NO_START.match(question) and not re.match(r"^\W*(yes|no)\b", answer, re.I):
        problems.append("this is a yes/no question: start the answer with Yes or No, then the numbers behind it")
    return answer, problems, results


def _openai_post(payload: dict, retries: int = 6) -> dict:
    """POST to OpenAI chat completions, backoff on 429/5xx."""
    body = json.dumps(payload).encode()
    last = None
    for attempt in range(retries):
        req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=body, headers={
            "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
            if e.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"OpenAI {last}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            last = repr(e)
        time.sleep(min(2 ** attempt, 30))
    raise RuntimeError(f"OpenAI: gave up after {retries} tries ({last})")


def _call(content: str, extra: str | None = None, model: str = WRITER_MODEL) -> tuple[dict, dict]:
    messages = [{"role": "user", "content": content}]
    if extra:
        messages.append({"role": "user", "content": extra})
    t = time.perf_counter()
    payload = {
        "model": model, "messages": messages, "max_tokens": 2500, "temperature": 0,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "answer", "schema": SCHEMA, "strict": True}},
    }
    if model.startswith("nvidia/nemotron"):
        # reasoning off: the maths is done by Python, and hidden reasoning
        # tokens are billed as output
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        d = nim.post("/chat/completions", payload, timeout=240)
    else:
        # OpenAI comparison writer: same prompt, schema and temperature; reasoning
        # off to match Nemotron's thinking-off setting
        payload["max_completion_tokens"] = payload.pop("max_tokens")
        payload["reasoning_effort"] = "none"
        d = _openai_post(payload)
    ms = (time.perf_counter() - t) * 1000
    usage = d.get("usage") or {}
    tin, tout = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
    text = d["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        raw = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        raw = {}
    call = {"node": "writer", "model": model, "tokens_in": tin, "tokens_out": tout,
            "cost": prices.cost(model, tin, tout), "ms": ms,
            "finish_reason": d["choices"][0].get("finish_reason"), "raw_text": text[:8000]}
    return raw, call


def write(question: str, pages: dict[str, str], feedback: str | None = None,
          model: str = WRITER_MODEL) -> Written:
    """pages: label -> passage block (label line + header + text), best first.
    feedback: what the fact check rejected last time, if this is a rewrite."""
    content = PROMPT.format(menu=formulas.library_menu(), question=question,
                            passages="\n\n".join(pages.values()))
    raw, call = _call(content, feedback, model)
    calls = [call]
    answer, problems, results = finish(raw, pages, question)
    call.update(checks=list(problems), answer=answer)
    if problems:  # one retry, with the reasons
        extra = ("Your previous reply had these problems. Fix them and reply again in the same format:\n- "
                 + "\n- ".join(problems) + "\n\nPrevious reply:\n" + json.dumps(raw)[:4000])
        raw, call = _call(content, extra, model)
        call["node"] = "writer_retry"
        calls.append(call)
        answer, problems, results = finish(raw, pages, question)
        call.update(checks=list(problems), answer=answer)
    ok = not problems and bool(raw.get("can_answer"))
    return Written(ok, answer, raw, problems, results, calls)


ABSTAIN_BASE = "I'm not confident enough to answer this from the filings."


def _fmt_number(n: dict) -> str:
    v = float(n.get("value", 0))
    text = f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{text} {n.get('unit', '')} ({n.get('page', '?')})".replace("  ", " ")


def abstain_message(w: "Written", fact_probs: dict | None = None, threshold: float = 0.5) -> str:
    """What a user sees when the agent abstains: only figures that passed the
    Python quote checks and that the fact check didn't doubt, plus results
    computed from them. Never the rejected answer sentence (3M dev run: the
    old message repeated "Yes... exceeds 1.0x")."""
    if not w.raw or any("quote" in c or "page" in c or "value" in c for c in w.checks):
        return ABSTAIN_BASE          # no reply, or its numbers failed the Python checks: show none
    probs = fact_probs or {}
    numbers = all_numbers(w.raw)
    doubted = {k for k in range(1, len(numbers) + 1) if probs.get(f"number_{k}", 1.0) < threshold}
    parts, k = [], 0
    in_calcs = {(float(i.get("value", 0)), i.get("page")) for c in w.raw.get("calculations", [])
                for i in c.get("inputs", [])}
    for f in w.raw.get("facts", []):
        k += 1
        if k not in doubted and (float(f.get("value", 0)), f.get("page")) not in in_calcs:
            parts.append(_fmt_number(f))
    calcs = w.raw.get("calculations", [])
    # results line up with calculations only if every one ran
    results = iter(w.tool_results if len(w.tool_results) == len(calcs) else [None] * len(calcs))
    for c in calcs:
        r = next(results, None)
        page_inputs = [n for n in c.get("inputs", []) if not is_ref(n)]   # same order as all_numbers
        idx = list(range(k + 1, k + 1 + len(page_inputs)))
        k += len(idx)
        ok_inputs = [(i, n) for i, n in zip(idx, page_inputs) if i not in doubted]
        parts += [f"{n.get('param', '?').replace('_', ' ')} {_fmt_number(n)}" for _, n in ok_inputs]
        if r is not None and len(ok_inputs) == len(idx):
            unit = _unit_for(r, c)
            parts.append(f"{r.tool.replace('_', ' ')} = {format_result(r.value, unit)}")
    if not parts:
        return ABSTAIN_BASE
    return ABSTAIN_BASE + " Checked figures: " + "; ".join(parts) + "."
