"""Offline tests for the AWS service layer (no network, no AWS, no models)."""
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag.service import agent_handler, api_handler, jobs, results  # noqa: E402

NOW = 1_800_000_000.0   # a fixed moment (2027-01-15 UTC)


class FakeClientError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class FakeTable:
    """Just enough of a boto3 DynamoDB Table for the expressions jobs.py uses."""

    def __init__(self):
        self.items: dict[str, dict] = {}

    def put_item(self, Item):
        self.items[Item["pk"]] = dict(Item)

    def get_item(self, Key):
        it = self.items.get(Key["pk"])
        return {"Item": dict(it)} if it else {}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues, ExpressionAttributeNames=None,
                    ConditionExpression=None, ReturnValues=None):
        pk, v = Key["pk"], ExpressionAttributeValues
        if UpdateExpression.startswith("ADD #c"):
            cur = self.items.get(pk, {})
            if "count" in cur and not cur["count"] < v[":cap"]:
                raise FakeClientError("ConditionalCheckFailedException")
            cur = self.items.setdefault(pk, {"pk": pk})
            cur["count"] = cur.get("count", 0) + v[":one"]
            cur["ttl"] = v[":ttl"]
            return {"Attributes": {"count": Decimal(cur["count"])}}
        item = self.items[pk]
        if "list_append" in UpdateExpression:
            item["steps"] = item.get("steps", []) + v[":step"]
        elif "#r" in UpdateExpression:
            item["status"], item["result"] = v[":s"], v[":r"]
        elif "#e" in UpdateExpression:
            item["status"], item["error"] = v[":s"], v[":e"]
        else:
            item["status"] = v[":s"]
        return {}


def event(body, route="POST /ask", path=None):
    e = {"routeKey": route, "body": body if isinstance(body, str) else json.dumps(body)}
    if path:
        e["pathParameters"] = path
    return e


def body_of(resp):
    return json.loads(resp["body"])


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("body", [
    None, [], "x", {}, {"question": "hi"}, {"mode": "careful"},
    {"question": "", "mode": "careful"}, {"question": "   ", "mode": "careful"},
    {"question": "x" * 501, "mode": "careful"}, {"question": 5, "mode": "careful"},
    {"question": "ok", "mode": "fast"}, {"question": "ok", "mode": None},
])
def test_validate_rejects(body):
    with pytest.raises(jobs.ValidationError):
        jobs.validate_ask(body)


def test_validate_accepts_and_trims():
    assert jobs.validate_ask({"question": "  What was revenue?  ", "mode": "always"}) == ("What was revenue?", "always")
    assert jobs.validate_ask({"question": "x" * 500, "mode": "careful"})[0] == "x" * 500


def test_modes_map_to_configs():
    assert jobs.MODES == {"careful": "D4", "always": "D1"}


def test_parse_job_id():
    good = "0b9f4c1e-5a2d-4c7e-9a1b-2f3e4d5c6b7a"
    assert jobs.parse_job_id(good) == good
    for bad in (None, "", "abc", "12345", "0b9f4c1e-5a2d-1c7e-9a1b-2f3e4d5c6b7a", "../x", 7):
        assert jobs.parse_job_id(bad) is None


# ---------------------------------------------------------------- daily cap
def test_cap_key_is_utc_date():
    assert jobs.cap_key(NOW) == "cap#2027-01-15"
    assert jobs.cap_key(NOW + 24 * 3600) == "cap#2027-01-16"


def test_cap_allows_50_then_blocks_then_resets_next_day():
    t = FakeTable()
    for i in range(50):
        assert jobs.consume_daily_slot(t, NOW) == i + 1
    with pytest.raises(jobs.CapExceeded):
        jobs.consume_daily_slot(t, NOW)
    assert t.items["cap#2027-01-15"]["count"] == 50       # a blocked call does not count
    assert jobs.consume_daily_slot(t, NOW + 24 * 3600) == 1


def test_cap_passes_other_errors_through():
    class Boom:
        def update_item(self, **kw):
            raise FakeClientError("ProvisionedThroughputExceededException")

    with pytest.raises(FakeClientError):
        jobs.consume_daily_slot(Boom(), NOW)


# ---------------------------------------------------------------- POST /ask, GET /jobs/{id}
def test_ask_creates_job_and_invokes_worker():
    t, invoked = FakeTable(), []
    resp = api_handler.handle_ask(event({"question": " Q? ", "mode": "careful"}), t, invoked.append, NOW)
    assert resp["statusCode"] == 202
    job_id = body_of(resp)["job_id"]
    assert jobs.parse_job_id(job_id) == job_id
    assert invoked == [job_id]
    item = t.items["job#" + job_id]
    assert item["status"] == "queued" and item["question"] == "Q?" and item["mode"] == "careful"
    assert item["steps"] == [] and item["ttl"] == int(NOW) + 24 * 3600


def test_ask_bad_input_is_400_and_uses_no_slot():
    t = FakeTable()
    for raw in ("not json", json.dumps({"question": "", "mode": "careful"}), json.dumps([1])):
        resp = api_handler.handle_ask({"body": raw}, t, lambda j: None, NOW)
        assert resp["statusCode"] == 400
    assert t.items == {}


def test_ask_429_when_cap_reached():
    t = FakeTable()
    t.items["cap#2027-01-15"] = {"pk": "cap#2027-01-15", "count": 50}
    resp = api_handler.handle_ask(event({"question": "Q", "mode": "careful"}), t, lambda j: None, NOW)
    assert resp["statusCode"] == 429
    assert "daily limit" in body_of(resp)["error"]


def test_ask_marks_job_error_if_worker_cannot_start():
    t = FakeTable()

    def boom(job_id):
        raise RuntimeError("secret-looking text")

    resp = api_handler.handle_ask(event({"question": "Q", "mode": "always"}), t, boom, NOW)
    assert resp["statusCode"] == 502
    job = next(v for k, v in t.items.items() if k.startswith("job#"))
    assert job["status"] == "error" and "secret-looking" not in job["error"]


def test_get_unknown_and_malformed_are_404():
    t = FakeTable()
    ok = "0b9f4c1e-5a2d-4c7e-9a1b-2f3e4d5c6b7a"
    assert api_handler.handle_get(event("", "GET /jobs/{id}", {"id": ok}), t)["statusCode"] == 404
    assert api_handler.handle_get(event("", "GET /jobs/{id}", {"id": "zzz"}), t)["statusCode"] == 404
    assert api_handler.handle_get({}, t)["statusCode"] == 404


def test_get_shapes_by_status():
    t = FakeTable()
    jid = "0b9f4c1e-5a2d-4c7e-9a1b-2f3e4d5c6b7a"
    item = jobs.new_job("Q", "careful", NOW, jid)
    t.put_item(item)
    get = lambda: body_of(api_handler.handle_get(event("", "GET /jobs/{id}", {"id": jid}), t))  # noqa: E731
    assert get() == {"job_id": jid, "status": "queued", "steps": []}
    jobs.set_running(t, jid)
    jobs.append_step(t, jid, {"node": "retrieve", "detail": "d", "ms": 5, "cost": 0.5})
    g = get()
    assert g["status"] == "running" and g["steps"][0]["cost"] == 0.5 and "result" not in g
    jobs.set_done(t, jid, {"answer": "A", "x": 1.5})
    g = get()
    assert g["status"] == "done" and g["result"] == {"answer": "A", "x": 1.5}
    jobs.set_error(t, jid, "bad " * 200)
    g = get()
    assert g["status"] == "error" and len(g["error"]) <= 300 and "result" not in g


def test_router_unknown_route_404(monkeypatch):
    assert api_handler.handler({"routeKey": "DELETE /x"}, None)["statusCode"] == 404


# ---------------------------------------------------------------- DynamoDB number handling
def test_ddb_roundtrip_converts_floats():
    d = {"a": 0.1, "b": [1, 2.5, {"c": 3.0}], "s": "x", "n": None}
    enc = jobs.to_ddb(d)
    assert isinstance(enc["a"], Decimal) and isinstance(enc["b"][2]["c"], Decimal)
    assert jobs.from_ddb(enc) == {"a": 0.1, "b": [1, 2.5, {"c": 3}], "s": "x", "n": None}


# ---------------------------------------------------------------- result conversion
def _trace():
    return [
        {"node": "rewrite", "model": "m", "cost": 0.0, "ms": 1200.4, "query": "AMD customer concentration",
         "company": "AMD", "fiscal_year": 2022},
        {"node": "embed_query", "model": "e", "cost": 0.0, "ms": 300.0},
        {"node": "rerank", "model": "r", "cost": 0.0, "ms": 2000.0, "pages": 50},
        {"node": "gate", "model": "gemini-decision-1", "cost": 0.002, "ms": 3000.0, "round": 1,
         "sent": ["P1", "P2"], "new_scores": {"P2": 0.4, "P1": 0.91}, "dropped": ["P2"], "enough": 0.88},
        {"node": "writer", "model": "w", "cost": 0.0, "ms": 9000.0, "answer": "Yes, 16%.\nDone.",
         "tools": [{"formula": "a/b", "inputs": {"a": 1}, "value": 1.2345, "unit": "%"}],
         "facts": [{"value": 16, "unit": "%", "page": "P1", "quote": "Customer A 16%"}]},
        {"node": "fact_check", "model": "gemini-decision-1", "cost": 0.001, "ms": 2500.0,
         "probs": {"c1": 0.97, "c2": 0.8, "contradiction": 0.02}, "failed": []},
    ]


def test_steps_from_has_site_shape():
    steps = results.steps_from(_trace())
    assert [s["kind"] for s in steps] == ["rewrite", "search", "gate", "write", "check"]
    assert steps[0] == {"kind": "rewrite", "query": "AMD customer concentration", "company": "AMD",
                        "fiscalYear": 2022, "ms": 1200}
    assert steps[1] == {"kind": "search", "pages": 50, "ms": 2300}            # rerank + embed time
    assert [x["label"] for x in steps[2]["scores"]] == ["P1", "P2"]            # sorted by page number
    assert steps[3]["answer"] == "Yes, 16%. Done." and steps[3]["tools"][0]["value"] == 1.23
    assert steps[4] == {"kind": "check", "lowestSupport": 0.8, "contradiction": 0.02, "failed": [], "ms": 2500}


def test_unknown_and_retry_nodes_never_crash():
    tr = _trace() + [{"node": "fallback", "ms": 1}, {"node": "brand_new_node", "ms": 1},
                     {"node": "retry_rewrite", "ms": 1, "query": "q2"}]
    kinds = [s["kind"] for s in results.steps_from(tr)]
    assert kinds[-1] == "rewrite" and len(kinds) == 6


def test_steps_match_recorded_runs_json():
    """The live converter gives the same steps as the site's recorded runs (when the saved runs exist)."""
    runs_json = ROOT / "site" / "src" / "data" / "runs.json"
    src = ROOT / "data" / "results" / "runs" / "D4"
    if not runs_json.exists() or not src.exists():
        pytest.skip("saved runs not available")
    data = json.loads(runs_json.read_text(encoding="utf-8"))
    folder = src / data["run"]
    checked = 0
    for run in data["runs"]:
        f = folder / f"{run['id']}.json"
        if not f.exists():
            continue
        rec = json.loads(f.read_text(encoding="utf-8"))
        assert results.steps_from(rec["trace"]) == run["steps"]
        checked += 1
    if not checked:
        pytest.skip("no matching saved run files")


def _state(outcome="answered"):
    kept = [SimpleNamespace(hit=SimpleNamespace(doc_name="AMD_2022_10K", page=11), score=0.94),
            SimpleNamespace(hit=SimpleNamespace(doc_name="AMD_2022_10K", page=3), score=None)]
    tr = _trace()
    return {"outcome": outcome, "answer": "Yes, 16%.", "reason": "r" * 400, "gate": SimpleNamespace(kept=kept),
            "trace": tr, "total_ms": 18000.0, "total_cost": sum(e["cost"] for e in tr)}


def test_build_run_matches_run_type():
    r = results.build_run("jid", "  What?\n", _state())
    assert set(r) == {"id", "company", "question", "outcome", "answer", "reason", "kept", "verdict",
                      "verdictReason", "reference", "listCost", "billed", "seconds", "steps"}
    assert r["id"] == "jid" and r["company"] == "AMD" and r["question"] == "What?"
    assert r["reason"] is None and r["verdict"] is None and r["reference"] == ""
    assert r["kept"] == [{"doc": "AMD_2022_10K", "page": 11, "p": 0.94}, {"doc": "AMD_2022_10K", "page": 3, "p": 0.0}]
    assert r["listCost"] == 0.003 and r["billed"] == 0.003 and r["seconds"] == 18.0
    json.dumps(r)


def test_build_run_abstained_keeps_reason_trimmed():
    r = results.build_run("j", "Q", _state("abstained"))
    assert r["outcome"] == "abstained" and len(r["reason"]) == 320


def test_cached_events_are_not_billed():
    tr = [{"node": "gate", "model": "gemini-decision-1", "cost": 0.5, "cached": True},
          {"node": "gate", "model": "gemini-decision-1", "cost": 0.25}]
    assert results.billed_cost(tr) == 0.25


# ---------------------------------------------------------------- step compaction
def test_compact_step_text_is_short_and_plain():
    up = {"trace": _trace()[:3]}
    s = results.compact_step("retrieve", up)
    assert set(s) == {"node", "detail", "ms", "cost"} and s["ms"] == 3500
    assert "AMD customer concentration" in s["detail"] and "50" in s["detail"]
    g = results.compact_step("gate", {"trace": [_trace()[3]]})
    assert "2 pages" in g["detail"] and "0.88" in g["detail"] and g["cost"] == 0.002
    assert results.compact_step("write", {"trace": [_trace()[4]]})["detail"].endswith("calculated 1 figure")
    assert results.compact_step("fact_check", {"trace": [_trace()[5]]})["detail"] == "Fact check passed"
    assert results.compact_step("answer", {"outcome": "answered"}) is None
    assert results.compact_step("abstain", None) is None


# ---------------------------------------------------------------- agent worker with a fake graph
class FakeGraph:
    def __init__(self, fail_after=None):
        self.fail_after = fail_after

    def stream(self, inputs, stream_mode):
        assert stream_mode == "updates" and inputs["question"]
        tr = _trace()
        kept = [SimpleNamespace(hit=SimpleNamespace(doc_name="D", page=1), score=0.9)]
        chunks = [
            {"retrieve": {"hits": [], "trace": tr[:3]}},
            {"gate": {"gate": SimpleNamespace(kept=kept), "trace": [tr[3]]}},
            {"write": {"trace": [tr[4]]}},
            {"fact_check": {"outcome": "answered", "answer": "Yes.", "trace": [tr[5]]}},
            {"answer": {}},
        ]
        for i, c in enumerate(chunks):
            if self.fail_after is not None and i == self.fail_after:
                raise RuntimeError("postgres://user:PASSWORD@host/db exploded")
            yield c


def _queued(t, mode="careful"):
    jid = "0b9f4c1e-5a2d-4c7e-9a1b-2f3e4d5c6b7a"
    t.put_item(jobs.new_job("What was it?", mode, NOW, jid))
    return jid


def test_run_job_streams_steps_then_result():
    t, configs = FakeTable(), []
    jid = _queued(t, "always")

    def make_graph(cfg):
        configs.append(cfg)
        return FakeGraph()

    run = agent_handler.run_job(jid, t, make_graph)
    assert configs == ["D1"]
    item = t.items["job#" + jid]
    assert item["status"] == "done" and item["result"]["id"] == jid
    assert [s["node"] for s in item["steps"]] == ["retrieve", "gate", "write", "fact_check"]
    assert run["outcome"] == "answered" and run["answer"] == "Yes."
    assert [s["kind"] for s in run["steps"]] == ["rewrite", "search", "gate", "write", "check"]
    # every float was turned into Decimal on the way into the table
    assert all(isinstance(s["cost"], Decimal) for s in item["steps"])


def test_careful_mode_uses_d4():
    t, configs = FakeTable(), []
    jid = _queued(t, "careful")
    agent_handler.run_job(jid, t, lambda c: (configs.append(c), FakeGraph())[1])
    assert configs == ["D4"]


def test_handler_error_path_hides_exception_text(monkeypatch):
    t = FakeTable()
    jid = _queued(t)
    monkeypatch.setattr(agent_handler, "_table", t)
    monkeypatch.setattr(agent_handler, "_secrets_loaded", True)
    monkeypatch.setattr(agent_handler, "_real_make_graph", lambda cfg: FakeGraph(fail_after=2))
    fake_boto3 = SimpleNamespace(client=lambda name: None)
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    with pytest.raises(RuntimeError):      # re-raised so Lambda counts an Error (the alarm watches it)
        agent_handler.handler({"job_id": jid}, None)
    item = t.items["job#" + jid]
    assert item["status"] == "error"
    assert "PASSWORD" not in item["error"] and "RuntimeError" in item["error"] and "Traceback" not in item["error"]
    assert len(item["steps"]) == 2          # progress made before the failure is kept


def test_handler_ignores_bad_event(monkeypatch):
    monkeypatch.setattr(agent_handler, "_table", FakeTable())
    monkeypatch.setattr(agent_handler, "_secrets_loaded", True)
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=lambda n: None))
    assert agent_handler.handler({"job_id": "nope"}, None) == {"ok": False}
    assert agent_handler.handler({}, None) == {"ok": False}


def test_load_secrets_sets_env_once():
    calls = []

    class Ssm:
        def get_parameter(self, Name, WithDecryption):
            calls.append((Name, WithDecryption))
            return {"Parameter": {"Value": "v-" + Name.rsplit("/", 1)[1]}}

    env: dict = {}
    agent_handler._secrets_loaded = False
    try:
        agent_handler.load_secrets(Ssm(), env)
        agent_handler.load_secrets(Ssm(), env)      # cached: no second round of calls
    finally:
        agent_handler._secrets_loaded = False
    assert len(calls) == 4 and all(w for _, w in calls)
    assert set(env) == {"GEMINI_API_KEY", "NVIDIA_API_KEY_1", "NVIDIA_API_KEY_2", "DATABASE_URL"}
    assert env["DATABASE_URL"] == "v-database-url"
