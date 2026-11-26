"""Offline tests for Step 6: swappable deciders (D0-D4) and Gemini Flash judge."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from secrag import agent, deciders, prices  # noqa: E402


def test_all_configs_exist_and_flash_has_price():
    assert set(deciders.CONFIGS) == {"D0", "D1", "D2", "D3", "D4"}
    assert not deciders.CONFIGS["D0"].gated and not deciders.CONFIGS["D1"].gated
    assert deciders.CONFIGS["D2"].gated and deciders.CONFIGS["D3"].gated and deciders.CONFIGS["D4"].gated
    assert prices.cost(deciders.FLASH_MODEL, 1000, 100) > 0


def test_parse_scores_handles_numbers_strings_and_bad_json():
    probs, errs = deciders._parse_scores('{"p1": 90, "p2": "15%", "p3": "yes", "p4": "bad"}', ["p1", "p2", "p3", "p4"])
    assert probs["p1"] == pytest.approx(0.90)
    assert probs["p2"] == pytest.approx(0.15)
    assert probs["p3"] == pytest.approx(1.0)
    assert probs["p4"] == pytest.approx(0.0)
    assert len(errs) == 1

    probs2, errs2 = deciders._parse_scores("not json at all", ["enough"])
    assert probs2["enough"] == 0.0 and errs2


def test_flash_ask_and_rank_with_flash():
    def fake_call(parts, model=deciders.FLASH_MODEL):
        return '{"page_P1": 85, "enough": 75}', 1000, 20, 120.0, []

    res = deciders.flash_ask("Question: q", {"page_P1": "useful?", "enough": "enough?"}, call_fn=fake_call)
    assert res.probs == {"page_P1": pytest.approx(0.85), "enough": pytest.approx(0.75)}
    assert res.cost == pytest.approx(prices.cost(deciders.FLASH_MODEL, 1000, 20))

    def fake_rank(parts, model=deciders.FLASH_MODEL):
        return '{"p1": 20, "p2": 95, "p3": 60}', 500, 15, 80.0, []

    rk = deciders.rank_with_flash("q", ["a", "b", "c"], call_fn=fake_rank)
    assert rk.order == [1, 2, 0]
    assert rk.probs[1] == pytest.approx(0.95)


def test_build_graph_accepts_every_config():
    for name in deciders.CONFIGS:
        g = agent.build_graph(retriever=None, config=name)
        assert "retrieve" in g.get_graph().nodes


def test_d0_ungated_graph_routes_write_to_answer(monkeypatch):
    from secrag import retrieve, writer

    class FakeHit:
        def __init__(self, i):
            self.id, self.doc_name, self.company, self.doc_period, self.page = i, "DOC", "CO", 2023, i
            self.header, self.text = f"CO | 10K | fiscal 2023 | page {i}", f"Revenue was ${i}00M"

    class FakeRetriever:
        companies = ["CO"]
        embed_tokens = 0

    monkeypatch.setattr(
        retrieve, "run_retrieval",
        lambda ret, q, cfg=None: retrieve.RetrievalResult(
            [FakeHit(i) for i in range(1, 6)],
            retrieve.Rewrite("q", None, None, 10, 5, 1.0),
        ),
    )
    monkeypatch.setattr(
        writer, "write",
        lambda q, pages, fb=None, model=None: writer.Written(
            True, "Revenue was $100M.", {"can_answer": True, "facts": [], "calculations": [], "claims": []},
            [], [], [{"node": "writer", "model": writer.WRITER_MODEL, "tokens_in": 10, "tokens_out": 5, "cost": 0.0, "ms": 1.0}],
        ),
    )
    g = agent.build_graph(FakeRetriever(), config="D0")
    s = agent.ask(g, "What was revenue?")
    assert s["outcome"] == "answered"
    assert s["answer"] == "Revenue was $100M."
