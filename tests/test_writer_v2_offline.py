"""Writer v2 fixes (2026-11-25), from the dev error analysis of the D4 run.
Each fix is general: no company or question from the benchmark."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from secrag import writer  # noqa: E402

PAGES = {
    "P1": "[P1]\nWidgetCo | 10K | fiscal 2022 | page 40\n\n"
          "| Inventories | 1,200 | 1,000 |\n| Cost of sales | 8,800 |\n| Net sales | 12,000 |",
    "P2": "[P2]\nWidgetCo | 10K | fiscal 2022 | page 41\n\n"
          "| Income tax (benefit) | (31) |\n| Income before taxes | 500 |",
}
INV_22 = {"value": 1200, "unit": "USD millions", "page": "P1", "quote": "Inventories | 1,200"}
INV_21 = {"value": 1000, "unit": "USD millions", "page": "P1", "quote": "Inventories | 1,200 | 1,000"}
COGS = {"value": 8800, "unit": "USD millions", "page": "P1", "quote": "Cost of sales | 8,800"}
SALES = {"value": 12000, "unit": "USD millions", "page": "P1", "quote": "Net sales | 12,000"}


def raw(calcs=(), facts=(), answer="", can_answer=True):
    return {"can_answer": can_answer, "facts": list(facts), "calculations": list(calcs),
            "answer": answer, "claims": [{"text": "x", "pages": ["P1"]}]}


def avg_then_turnover(ref_page="c1"):
    return [
        {"id": "c1", "tool": "average", "formula": None, "unit": None,
         "inputs": [{"param": "a", **INV_22}, {"param": "b", **INV_21}]},
        {"id": "c2", "tool": "inventory_turnover", "formula": None, "unit": None,
         "inputs": [{"param": "cost_of_goods_sold", **COGS},
                    {"param": "average_inventory", "value": 0, "unit": "USD millions",
                     "page": ref_page, "quote": ""}]},
    ]


# ------------------------------------------------ fix 1: chained calculations
def test_calculation_can_use_an_earlier_result():
    answer, problems, results = writer.finish(
        raw(avg_then_turnover(), answer="Inventory turnover was {c2}."), PAGES, "What was inventory turnover?")
    assert problems == []
    assert results[1].inputs["average_inventory"] == pytest.approx(1100)   # Python's value, not the writer's 0
    assert answer == "Inventory turnover was 8.00."


def test_reference_must_be_an_earlier_calculation():
    calcs = avg_then_turnover(ref_page="c2")          # refers to itself
    _, problems, _ = writer.finish(raw(calcs, answer="It was {c2}."), PAGES, "What was it?")
    assert any("c2" in p and "earlier" in p for p in problems)
    calcs = avg_then_turnover(ref_page="c9")          # no such calculation
    _, problems, _ = writer.finish(raw(calcs, answer="It was {c2}."), PAGES, "What was it?")
    assert any("c9" in p for p in problems)


def test_a_fact_cannot_cite_a_calculation():
    fact = dict(INV_22, page="c1", quote="")
    _, problems, _ = writer.finish(raw(avg_then_turnover(), [fact], "It was {c2}."), PAGES, "What was it?")
    assert any("fact_1" in p for p in problems)


def test_chained_inputs_are_not_sent_to_the_page_checks():
    names = [n["name"] for n in writer.all_numbers(raw(avg_then_turnover()))]
    assert "c2.average_inventory" not in names and "c2.cost_of_goods_sold" in names


# ------------------------------------------------ fix 2: number rule by answer type
def test_number_answer_needs_one_number_not_all():
    # extra comparison facts no longer sink a correct answer
    answer = "Net sales were $12,000 million."
    _, problems, _ = writer.finish(raw(facts=[SALES, COGS], answer=answer), PAGES, "What were net sales?")
    assert problems == []


def test_number_answer_with_no_number_fails():
    _, problems, _ = writer.finish(raw(facts=[SALES], answer="Net sales were large."), PAGES, "What were net sales?")
    assert any("number" in p for p in problems)


def test_computed_answer_must_show_its_result():
    calcs = avg_then_turnover()
    _, problems, _ = writer.finish(raw(calcs, answer="Turnover was healthy."), PAGES, "What was turnover?")
    assert any("number" in p for p in problems)


def test_text_answer_needs_no_number():
    answer = "None. The filing reports no acquisitions in the year."
    _, problems, _ = writer.finish(raw(answer=answer), PAGES, "What acquisitions did WidgetCo make?")
    assert problems == []


# ------------------------------------------------ fix 3: minus signs
def test_negative_value_in_brackets_passes_quote_check():
    tax = {"value": -31, "unit": "USD millions", "page": "P2", "quote": "Income tax (benefit) | (31)"}
    pre = {"value": 500, "unit": "USD millions", "page": "P2", "quote": "Income before taxes | 500"}
    calcs = [{"id": "c1", "tool": "calculator", "formula": "tax / pretax * 100", "unit": "%",
              "inputs": [{"param": "tax", **tax}, {"param": "pretax", **pre}]}]
    answer, problems, _ = writer.finish(raw(calcs, answer="The effective tax rate was {c1}."), PAGES, "Rate?")
    assert problems == [] and answer == "The effective tax rate was -6.20%."


def test_prompt_says_brackets_mean_negative():
    assert "-1749" in writer.PROMPT


# ------------------------------------------------ fix 4: output formatting
@pytest.mark.parametrize("written,expected", [
    ("Margin was {c1}%.", "Margin was 73.33%."),
    ("Margin was {c1} %.", "Margin was 73.33%."),
    ("Margin was {c1}.", "Margin was 73.33%."),
])
def test_unit_written_after_placeholder_is_not_doubled(written, expected):
    calcs = [{"id": "c1", "tool": "calculator", "formula": "cogs / sales * 100", "unit": "%",
              "inputs": [{"param": "cogs", **COGS}, {"param": "sales", **SALES}]}]
    answer, problems, _ = writer.finish(raw(calcs, answer=written), PAGES, "What share?")
    assert problems == [] and answer == expected


def test_scale_unit_is_not_doubled():
    calcs = [{"id": "c1", "tool": "calculator", "formula": "cogs / 1000", "unit": "USD billions",
              "inputs": [{"param": "cogs", **COGS}]}]
    answer, _, _ = writer.finish(raw(calcs, answer="It was {c1} USD billions."), PAGES, "How much?")
    assert answer == "It was 8.80 USD billions."


@pytest.mark.parametrize("question,expected", [
    ("What share? Round to one decimal place.", "73.3%"),
    ("What share? Answer in percents, rounded to two decimal places.", "73.33%"),
    ("What share, rounded to the nearest whole number?", "73%"),
    ("What share?", "73.33%"),
])
def test_rounding_follows_the_question(question, expected):
    calcs = [{"id": "c1", "tool": "calculator", "formula": "cogs / sales * 100", "unit": "%",
              "inputs": [{"param": "cogs", **COGS}, {"param": "sales", **SALES}]}]
    answer, _, _ = writer.finish(raw(calcs, answer="It was {c1}."), PAGES, question)
    assert answer == f"It was {expected}."


# ------------------------------------------------ quote check: "..." gaps and escaped text
ROW_PAGE = "| Adjusted EPS (diluted)<sup>2</sup> | $10.15 | $9.80 | 3.6% |"


@pytest.mark.parametrize("quote", [
    "Adjusted EPS (diluted) ... $10.15 ... $9.80 ... 3.6%",
    "Adjusted EPS (diluted) … $10.15 … $9.80",
    "Adjusted EPS (diluted)\\u003c/sup\\u003e|$10.15|$9.80|3.6%",
    "Adjusted EPS (diluted)\\\\u003c/sup\\\\u003e|$10.15|$9.80|3.6%",
])
def test_quote_with_gaps_or_escapes_is_found(quote):
    assert writer.quote_on_page(quote, ROW_PAGE)


@pytest.mark.parametrize("quote", [
    "Adjusted EPS (diluted) ... $10.15 ... $9.90",     # wrong number still fails
    "Adjusted EPS (diluted) ... $9.80 ... $10.15",     # pieces out of order still fail
    "...",                                             # nothing but a gap
])
def test_gaps_do_not_loosen_the_numbers(quote):
    assert not writer.quote_on_page(quote, ROW_PAGE)


# ------------------------------------------------ fix 5: "none" is an answer
def test_prompt_says_none_is_an_answer():
    p = writer.PROMPT.lower()
    assert "did not happen" in p and "is an answer" in p
