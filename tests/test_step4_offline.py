"""Offline tests for Step 4: no API calls. Model replies are faked.

  uv run pytest -q
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from secrag import factcheck, formulas, gate, prices, writer  # noqa: E402
from secrag.decisions import Asked  # noqa: E402


# ---------------------------------------------------------------- formulas
def test_library_formulas_take_values():
    r = formulas.run_tool("gross_margin", {"revenue": 34229.0, "cost_of_goods_sold": 19232.0})
    assert r.value == pytest.approx(43.81, abs=0.01) and r.unit == "%"
    r = formulas.run_tool("free_cash_flow", {"operating_cash_flow": 5591.0, "capital_expenditures": -1749.0})
    assert r.value == 5591 - 1749
    assert formulas.run_tool("percent_change", {"old": 1749, "new": 5591}).value == \
        pytest.approx((5591 - 1749) / 1749 * 100)
    assert len(formulas.LIBRARY) >= 20


def test_library_errors():
    with pytest.raises(formulas.ToolError, match="unknown tool"):
        formulas.run_tool("magic_ratio", {})
    with pytest.raises(formulas.ToolError, match="missing"):
        formulas.run_tool("current_ratio", {"current_assets": 1})
    with pytest.raises(formulas.ToolError, match="not an input of current_ratio"):
        formulas.run_tool("current_ratio", {"current_assets": 1, "current_liabilities": 2, "cash": 3})
    with pytest.raises(formulas.ToolError, match="divide by zero"):
        formulas.run_tool("current_ratio", {"current_assets": 1, "current_liabilities": 0})


def test_quote_check_reads_markdown_tables():
    # parsed pages are Markdown tables; a true quote must not be rejected for the | ** <br> markup,
    # and a row label may sit several cells before the number (wide tables)
    page = ("[P1]\nCo | 10Q | fiscal 2023 | page 9\n\n"
            "|**Net widgets**|**5,144**<br>**$**|**20.1**|**4,814**<br>**$**|**20.0**|6.9|")
    pages = {"P1": page}
    for quote, value in [("Net widgets 5,144 $ 20.1", 20.1), ("Net widgets 4,814 $ 20.0", 20.0),
                         ("**Net widgets**|**4,814**<br>**$**|**20.0**", 20.0)]:
        raw = {"can_answer": True, "facts": [{"value": value, "unit": "%", "page": "P1", "quote": quote}],
               "calculations": [], "answer": f"It was {value}%.", "claims": []}
        assert writer.check(raw, pages) == [], quote
    raw = {"can_answer": True, "facts": [{"value": 20.0, "unit": "%", "page": "P1", "quote": "Gross widgets 20.0"}],
           "calculations": [], "answer": "20.0%", "claims": []}
    assert writer.check(raw, pages) != []


def test_calculator():
    v = {"capex": 1749, "revenue": 34229}
    assert formulas.calculator("capex / revenue * 100", v) == pytest.approx(5.1097, abs=1e-3)
    assert formulas.calculator("round((capex - 49) / 2, 1)", v) == 850.0
    assert formulas.calculator("-capex + 1", v) == -1748
    r = formulas.run_tool("calculator", v, formula="capex / revenue * 100", unit="%")
    assert r.unit == "%"


@pytest.mark.parametrize("bad", ["__import__('os').system('x')", "capex.real", "capex ** 2",
                                 "[capex]", "open('f')", "capex if 1 else 2", "unknown * 2", "1 / 0"])
def test_calculator_refuses(bad):
    with pytest.raises(formulas.ToolError):
        formulas.calculator(bad, {"capex": 1749})


# ---------------------------------------------------------------- writer checks
PAGES = {
    "P6": "[P6]\n3M | 10K | fiscal 2022 | page 54\n\nPurchases of property, plant and equipment (PP&E) (1,749)",
    "P2": "[P2]\n3M | 10K | fiscal 2022 | page 50\n\nNet sales $ 34,229",
}
CAPEX = {"value": 1749, "unit": "USD millions", "page": "P6",
         "quote": "Purchases of property, plant and equipment (PP&E) (1,749)"}
REVENUE = {"value": 34229, "unit": "USD millions", "page": "P2", "quote": "Net sales $ 34,229"}


def calc(cid="c1", tool="calculator", formula="capex / revenue * 100", unit="%", inputs=None):
    if inputs is None:
        inputs = [{"param": "capex", **CAPEX}, {"param": "revenue", **REVENUE}]
    return {"id": cid, "tool": tool, "formula": formula, "unit": unit, "inputs": inputs}


def good_raw(**over):
    raw = {
        "can_answer": True,
        "facts": [],
        "calculations": [calc()],
        "answer": "3M's FY2022 capex of $1,749 million was {c1} of revenue ($34,229 million).",
        "claims": [{"text": "3M's FY2022 capex was $1,749 million", "pages": ["P6"]}],
    }
    raw.update(over)
    return raw


Q = "What was 3M's FY2022 capex as a share of revenue?"


def test_calculation_fills_placeholder():
    answer, problems, results = writer.finish(good_raw(), PAGES, Q)
    assert problems == []
    assert results[0].value == pytest.approx(5.11, abs=0.01)
    assert answer == "3M's FY2022 capex of $1,749 million was 5.11% of revenue ($34,229 million)."


def test_lookup_writes_number_directly():
    # Nike / Amcor trial bug: a plain lookup must not need any placeholder
    raw = good_raw(calculations=[], facts=[CAPEX], answer="3M's FY2022 capex was $1,749 million.")
    answer, problems, _ = writer.finish(raw, PAGES, "What was 3M's FY2022 capex?")
    assert problems == [] and answer == "3M's FY2022 capex was $1,749 million."


def test_lookup_rounded_in_answer_is_fine():
    # Amcor: the page prints 1,615.9 and the answer may say $1,616 million
    raw = good_raw(calculations=[], facts=[dict(CAPEX, value=1748.6, quote="(1,749)")],
                   answer="Capex was $1,749 million.")
    pages = {"P6": PAGES["P6"].replace("(1,749)", "(1,749) (1748.6)")}
    raw["facts"][0]["quote"] = "(1748.6)"
    _, problems, _ = writer.finish(raw, pages, "What was capex?")
    assert problems == []


@pytest.mark.parametrize("bad", ["{result} USD millions", "{net_trade_receivables_2020} USD millions",
                                 "It was {c2}."])
def test_unfilled_placeholder_fails(bad):
    raw = good_raw(calculations=[], facts=[CAPEX], answer=bad)
    _, problems, _ = writer.finish(raw, PAGES, "What was 3M's FY2022 capex?")
    assert any("placeholder" in p for p in problems)


def test_fact_value_must_appear_in_answer():
    raw = good_raw(calculations=[], facts=[CAPEX], answer="3M's FY2022 capex was large.")
    _, problems, _ = writer.finish(raw, PAGES, "What was 3M's FY2022 capex?")
    assert any("1749" in p and "answer" in p for p in problems)


def test_several_calculations_for_a_comparison():
    # Boeing-style: two margins, then compare
    raw = good_raw(calculations=[
        calc("c1", "net_margin", None, None, [{"param": "net_income", **CAPEX}, {"param": "revenue", **REVENUE}]),
        calc("c2", "calculator", "capex / revenue * 100 * 2", "%")],   # v3 rule: only standard constants
        answer="Yes. It rose from {c1} to {c2}.")
    answer, problems, results = writer.finish(raw, PAGES, "Did it rise?")
    assert problems == [] and len(results) == 2 and answer == "Yes. It rose from 5.11% to 10.22%."


def test_structured_inputs_are_checked_against_pages():
    bad = dict(REVENUE, quote="Net sales $ 35,000")
    raw = good_raw(calculations=[calc(inputs=[{"param": "capex", **CAPEX}, {"param": "revenue", **bad}])])
    assert any("quote is not on P2" in p for p in writer.check(raw, PAGES))
    raw = good_raw(calculations=[calc(inputs=[{"param": "capex", **dict(CAPEX, page="P9")},
                                              {"param": "revenue", **REVENUE}])])
    assert any("not one of the passages" in p for p in writer.check(raw, PAGES))
    raw = good_raw(calculations=[calc(inputs=[{"param": "capex", **dict(CAPEX, value=1700)},
                                              {"param": "revenue", **REVENUE}])])
    assert any("does not appear in its quote" in p for p in writer.check(raw, PAGES))
    raw = good_raw(claims=[{"text": "x", "pages": ["P77"]}])
    assert any("unknown pages" in p for p in writer.check(raw, PAGES))


def test_library_tool_with_wrong_param_names_fails():
    raw = good_raw(calculations=[calc("c1", "net_margin", None, None,
                                      [{"param": "income", **CAPEX}, {"param": "revenue", **REVENUE}])])
    _, problems, _ = writer.finish(raw, PAGES, Q)
    assert any("net_margin" in p for p in problems)


def test_yes_no_question_needs_yes_or_no_first():
    # JnJ trial bug: "0.1 percentage points" with no conclusion
    q = "Did JnJ's net earnings as a percent of sales increase in Q2 of FY2023?"
    raw = good_raw(answer="{c1}")
    _, problems, _ = writer.finish(raw, PAGES, q)
    assert any("Yes or No" in p for p in problems)
    raw = good_raw(answer="Yes. It was {c1}, up from 5.0%.")
    _, problems, _ = writer.finish(raw, PAGES, q)
    assert problems == []


def test_calculator_unit_is_written():
    raw = good_raw(calculations=[calc(formula="capex / revenue * 100 - 4", unit="percentage points")],
                   answer="It was {c1}.")                     # v3 rule: only standard constants (was "- 5")
    answer, problems, _ = writer.finish(raw, PAGES, Q)
    assert problems == [] and answer == "It was 1.11 percentage points."


# ---------------------------------------------------------------- gate
@dataclass
class FakeHit:
    id: int
    doc_name: str = "3M_2022_10K"
    page: int = 0
    header: str = "3M | 10K | fiscal 2022 | page 1"
    text: str = "text"
    ranks: dict = field(default_factory=dict)


def make_ask(rounds):
    """rounds: list of (page_scores_by_label, enough) returned in order."""
    calls = []

    def ask(payload, questions):
        scores, enough = rounds[len(calls)]
        calls.append(questions)
        probs = {k: scores[k[5:]] for k in questions if k.startswith("page_")}
        probs["enough"] = enough
        return Asked(probs, 1000, 300.0)
    return ask, calls


def test_gate_widens_and_carries():
    hits = [FakeHit(i) for i in range(50)]
    ask, calls = make_ask([
        ({"P1": 0.85, "P2": 0.40, "P3": 0.12, "P4": 0.05, "P5": 0.30}, 0.55),
        ({"P6": 0.95, "P7": 0.08, "P8": 0.35, "P9": 0.10, "P10": 0.22}, 0.88),
    ])
    g = gate.run_gate("q", hits, ask=ask)
    assert g.enough and len(g.rounds) == 2
    assert [p.label for p in g.kept] == ["P1", "P2", "P5", "P6", "P8", "P10"]
    assert g.rounds[1].sent == ["P1", "P2", "P5", "P6", "P7", "P8", "P9", "P10"]
    assert set(calls[1]) == {"page_P6", "page_P7", "page_P8", "page_P9", "page_P10", "enough"}  # no re-scoring
    assert g.rounds[0].dropped == ["P3", "P4"]
    assert g.cost == pytest.approx(2 * 1000 * 0.10 / 1e6)


def test_gate_stops_at_rank_20():
    hits = [FakeHit(i) for i in range(50)]
    rounds = [({f"P{i}": 0.5 for i in range(r * 5 + 1, r * 5 + 6)}, 0.3) for r in range(6)]
    ask, calls = make_ask(rounds)
    g = gate.run_gate("q", hits, ask=ask)
    assert not g.enough and len(calls) == 4 and g.next_rank == 20


def test_writer_pages_sorted_and_capped():
    pages = [gate.Page(f"P{i}", FakeHit(i), score=s) for i, s in enumerate([0.3, 0.9, None, 0.6] * 4, 1)]
    out = gate.writer_pages(pages)
    assert len(out) == 10 and out[0].score == 0.9
    assert [p.score for p in out] == sorted([p.score for p in out], key=lambda x: -1 if x is None else x,
                                            reverse=True)


# ---------------------------------------------------------------- fact check + prices + graph
def test_fact_check_flags_weak_items():
    def ask(payload, questions):
        assert "number_1" in questions and "contradiction" in questions
        return Asked({"claim_1": 0.9, "number_1": 0.2, "number_2": 0.95, "contradiction": 0.1}, 2000, 200.0)
    fc = factcheck.fact_check("q", "answer", good_raw(), PAGES, ask=ask)
    assert not fc.passed and len(fc.failed) == 1 and "capex" in fc.failed[0]


def test_prices_never_silently_zero():
    assert prices.cost("mistralai/mistral-large-4-1t-a52b", 1_000_000, 1_000_000) == pytest.approx(1.36 + 4.18)
    with pytest.raises(KeyError):
        prices.cost("some-unpriced-model", 10)


def test_graph_compiles():
    from secrag.agent import build_graph
    g = build_graph(retriever=None)
    assert set(g.get_graph().nodes) >= {"retrieve", "gate", "retry_query", "fallback", "write",
                                        "fact_check", "answer", "abstain"}


def test_memo_replays_marked_cached():
    from secrag.agent import _memo
    cache, calls = {}, []
    fn = lambda: calls.append(1) or {"x": 1, "trace": [{"node": "gate", "cost": 0.1}]}  # noqa: E731
    first = _memo(cache, ("gate", "q"), fn)
    second = _memo(cache, ("gate", "q"), fn)
    assert len(calls) == 1 and not first["trace"][0].get("cached") and second["trace"][0]["cached"]


# ---------------------------------------------------------------- dev-run bugs, 2026-11-25
def test_scale_change_billions_to_millions_is_accepted():
    # Verizon: page says "$308 billion"; the writer records 308,000 USD millions
    pages = {"P5": "[P5]\nCo | 10K | fiscal 2022 | page 40\n\nOur total gross investment was approximately $308 billion."}
    fact = {"value": 308000, "unit": "USD millions", "page": "P5",
            "quote": "Our total gross investment was approximately $308 billion"}
    raw = {"can_answer": True, "facts": [fact], "calculations": [],
           "answer": "Gross investment was $308 billion.", "claims": []}
    assert writer.check(raw, pages) == []
    _, problems, _ = writer.finish(raw, pages, "How much was gross investment?")
    assert problems == []
    raw["facts"][0]["value"] = 309000   # a wrong number must still fail
    assert any("does not appear in its quote" in p for p in writer.check(raw, pages))


def test_retry_gate_carries_pages_kept_before():
    # 3M: the best page (scored 0.94) was kept in pass 1, then lost when the retry started fresh
    hits = [FakeHit(i) for i in range(50)]
    carried = [gate.Page("P1", FakeHit(999), score=0.94)]
    ask, calls = make_ask([({f"P{i}": 0.5 for i in range(51, 56)}, 0.8)])
    g = gate.run_gate("q", hits, label_offset=50, carried=carried, ask=ask)
    assert g.rounds[0].sent[0] == "P1" and "page_P1" not in calls[0]   # sent again, not re-scored
    assert g.kept[0].label == "P1" and g.enough


def test_fact_that_only_feeds_a_calculation_need_not_be_in_answer():
    # Verizon replay: the writer listed calculation inputs under "facts" too
    raw = good_raw(facts=[CAPEX, REVENUE], answer="Capex was {c1} of revenue.")
    _, problems, _ = writer.finish(raw, PAGES, Q)
    assert problems == []
    raw = good_raw(facts=[dict(CAPEX, value=999, quote="(1,749)")], answer="Capex was {c1} of revenue.")
    raw["facts"][0]["value"] = 1749
    raw["calculations"] = []
    raw["answer"] = "Capex was big."
    _, problems, _ = writer.finish(raw, PAGES, Q)
    assert any("states none of the numbers" in p for p in problems)   # a number answer must show a number (v2 rule)


def test_prompt_names_no_benchmark_company():
    # leakage guard (no-tuning rule): prompt examples must use invented names and numbers
    import json as _json
    info = Path(__file__).resolve().parents[1] / "data" / "raw" / "financebench_document_information.jsonl"
    if not info.exists():
        pytest.skip("FinanceBench document info not downloaded")
    companies = {_json.loads(l)["company"] for l in info.open(encoding="utf-8")}
    text = (writer.PROMPT + formulas.library_menu()).lower()
    leaked = sorted(c for c in companies if len(c) > 3 and c.lower() in text)
    assert leaked == []
    assert "match them by meaning" in " ".join(writer.PROMPT.split())


# ---------------------------------------------------------------- abstain message
def _written(raw, checks=()):
    answer, problems, results = writer.finish(raw, PAGES, Q)
    return writer.Written(False, answer, raw, list(checks) or problems, results, [])


def test_abstain_message_shows_checked_numbers_not_the_rejected_sentence():
    # 3M dev run: the abstain text repeated "Yes... exceeds 1.0x", a claim the fact check rejected
    w = _written(good_raw(answer="Yes. Capex was {c1} of revenue, which is huge."))
    msg = writer.abstain_message(w)
    assert "huge" not in msg and "Yes" not in msg
    assert "$1,749" in msg or "1,749" in msg
    assert "34,229" in msg and "5.11%" in msg


def test_abstain_message_drops_numbers_the_fact_check_doubted():
    w = _written(good_raw())
    msg = writer.abstain_message(w, fact_probs={"number_1": 0.2, "number_2": 0.95}, threshold=0.5)
    assert "1,749" not in msg and "34,229" in msg
    assert "5.11%" not in msg        # a result built on a doubted input isn't shown either


def test_abstain_message_when_nothing_was_checked():
    w = writer.Written(False, "", {}, ["the reply was not valid JSON in the required format"], [], [])
    msg = writer.abstain_message(w)
    assert msg.startswith("I'm not confident") and "Checked figures" not in msg
