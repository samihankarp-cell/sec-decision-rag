"""Offline tests for Step 5: grader, agreement metrics, and benchmark helpers."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from secrag import grader, prices  # noqa: E402


def test_grader_models_have_prices():
    for model in grader.GRADER_MODELS.values():
        c = prices.cost(model, 1000, 100)
        assert c > 0


def test_grader_prompt_names_no_benchmark_company():
    info = Path(__file__).resolve().parents[1] / "data" / "raw" / "financebench_document_information.jsonl"
    if not info.exists():
        pytest.skip("FinanceBench document info not downloaded")
    companies = {json.loads(l)["company"] for l in info.open(encoding="utf-8")}
    text = grader.PROMPT.lower()
    leaked = sorted(c for c in companies if len(c) > 3 and c.lower() in text)
    assert leaked == []


def test_grader_abstention_makes_no_api_call():
    called = []
    res = grader.grade(
        "What was revenue?", "$100M", "I'm not confident...", "abstained",
        post_fn=lambda *a, **k: called.append(1),
    )
    assert res.verdict == "abstained"
    assert res.cost == 0.0
    assert called == []


def test_grader_parses_json_and_fences():
    v, r = grader.parse_verdict('```json\n{"verdict": "correct", "reason": "Exact match"}\n```')
    assert v == "correct" and r == "Exact match"

    v, r = grader.parse_verdict('{"verdict": "incorrect", "reason": "Wrong year"}')
    assert v == "incorrect" and r == "Wrong year"

    v, _ = grader.parse_verdict("This is unparseable gibberish.")
    assert v == "incorrect"


def test_grader_calls_post_and_prices_tokens():
    def fake_post(path, payload, timeout=120):
        assert payload["model"] == grader.GRADER_MODELS["ultra"]
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        return {
            "choices": [{"message": {"content": '{"verdict": "correct", "reason": "Matches $1.6B"}'}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 20},
        }

    res = grader.grade("What was capex?", "$1.6B", "$1,600 million.", "answered",
                       model=grader.GRADER_MODELS["ultra"], post_fn=fake_post)
    assert res.verdict == "correct"
    assert res.tokens_in == 500 and res.tokens_out == 20
    assert res.cost == pytest.approx(prices.cost(grader.GRADER_MODELS["ultra"], 500, 20))


def test_agreement_and_kappa():
    h = ["correct"] * 6 + ["incorrect"] * 4
    j = ["correct"] * 5 + ["incorrect"] + ["correct"] + ["incorrect"] * 3
    m = grader.agreement(h, j)
    assert m["n"] == 10 and m["agree"] == 8
    assert m["agreement_pct"] == pytest.approx(80.0)
    # po = 0.8, pe = 0.6*0.6 + 0.4*0.4 = 0.52 -> kappa = 0.28 / 0.48 = 0.5833...
    assert m["kappa"] == pytest.approx(0.28 / 0.48, abs=1e-4)
