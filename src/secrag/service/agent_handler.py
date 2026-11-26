"""Lambda `secrag-agent`: runs the agent for one queued job and reports progress into DynamoDB.

Started asynchronously by secrag-api with {"job_id": "..."}. After each finished graph node a
short step is appended to the job item (the site shows them while it polls); at the end the full
result is written in the same JSON shape the site renders for recorded runs.
"""
import os
import sys
import threading
import time
import traceback

from secrag.service import jobs, results

# SSM SecureString parameter -> environment variable the secrag modules read.
SECRET_PARAMS = {
    "/secrag/gemini-api-key": "GEMINI_API_KEY",
    "/secrag/nvidia-api-key-1": "NVIDIA_API_KEY_1",
    "/secrag/nvidia-api-key-2": "NVIDIA_API_KEY_2",
    "/secrag/database-url": "DATABASE_URL",
}

_secrets_loaded = False
_table = None
_conn = None


def load_secrets(ssm, environ=None) -> None:
    """Fetch the 4 secrets once per container (cold start) and export them as env vars.
    Must run before any secrag module that reads the environment is imported."""
    global _secrets_loaded
    environ = os.environ if environ is None else environ
    if _secrets_loaded:
        return
    for name, var in SECRET_PARAMS.items():
        environ[var] = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    _secrets_loaded = True


def run_job(job_id: str, table, make_graph, now=time.perf_counter) -> dict:
    """Run one job end to end. make_graph(config_name) -> a compiled graph (real or fake).
    Returns the Run dict that was stored. Raises on failure (the caller marks the job as error)."""
    item = jobs.get_job(table, job_id)
    if item is None:
        raise LookupError("job not found")
    question, mode = item["question"], item["mode"]
    graph = make_graph(jobs.MODES[mode])
    jobs.set_running(table, job_id)

    state: dict = {"trace": []}
    t0 = now()
    for chunk in graph.stream({"question": question, "trace": []}, stream_mode="updates"):
        for node, update in chunk.items():
            update = update or {}
            for k, v in update.items():
                if k == "trace":
                    state["trace"] = state["trace"] + list(v)
                else:
                    state[k] = v
            step = results.compact_step(node, update)
            if step:
                jobs.append_step(table, job_id, step)
    state["total_ms"] = (now() - t0) * 1000
    state["total_cost"] = sum(e.get("cost", 0.0) for e in state["trace"])
    run = results.build_run(job_id, question, state)
    jobs.set_done(table, job_id, run)
    return run


def _real_make_graph(config_name: str):
    from secrag import agent, db
    from secrag.retrieve import Retriever
    from secrag.writer import WRITER_MODEL

    global _conn
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass
    _conn = conn = db.connect()   # fresh per job: Neon closes idle connections between invocations
    return agent.build_graph(Retriever(conn), WRITER_MODEL, config=config_name)


def _get_table():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(os.environ["JOBS_TABLE"])
    return _table


def handler(event, context):
    import boto3

    load_secrets(boto3.client("ssm"))
    os.environ.setdefault("SECRAG_PARSED_DIR", "parsed_nemo")
    table = _get_table()
    job_id = jobs.parse_job_id((event or {}).get("job_id"))
    if not job_id:
        print("agent: bad event, no valid job_id", file=sys.stderr)
        return {"ok": False}

    # If the Lambda is about to hit its time limit, say so instead of leaving the job "running".
    watchdog = None
    if context is not None and hasattr(context, "get_remaining_time_in_millis"):
        seconds = max(1.0, context.get_remaining_time_in_millis() / 1000 - 8)
        watchdog = threading.Timer(seconds, lambda: jobs.set_error(
            table, job_id, "This question took too long to answer. Please try a simpler one."))
        watchdog.daemon = True
        watchdog.start()
    try:
        run_job(job_id, table, _real_make_graph)
    except Exception as e:
        traceback.print_exc()          # CloudWatch only; the job item gets the short message
        jobs.set_error(table, job_id, jobs.safe_error_message(e))
        raise                          # still a failed invocation, so the secrag-agent-errors alarm sees it
    finally:
        if watchdog:
            watchdog.cancel()
    return {"ok": True}
