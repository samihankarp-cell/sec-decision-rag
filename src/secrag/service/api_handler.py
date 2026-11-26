"""Lambda `secrag-api`: POST /ask starts a job, GET /jobs/{id} reports it.

Why two calls: the agent takes 25-100 s, but API Gateway HTTP APIs cut a request off at 30 s, so
/ask only queues the job (async invoke of the worker Lambda) and the site polls /jobs/{id}.
"""
import base64
import json
import os

from secrag.service import jobs

_table = None
_lambda = None


def _get_table():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(os.environ["JOBS_TABLE"])
    return _table


def _get_lambda():
    global _lambda
    if _lambda is None:
        import boto3
        _lambda = boto3.client("lambda")
    return _lambda


def _resp(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": jobs.json_body(body)}


def _decode_body(event: dict):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        raise jobs.ValidationError("The request body must be JSON.")


def handle_ask(event: dict, table, invoke_agent, now: float | None = None) -> dict:
    """invoke_agent(job_id) starts the worker asynchronously. Pure of AWS: fakes plug in for tests."""
    try:
        question, mode = jobs.validate_ask(_decode_body(event))
    except jobs.ValidationError as e:
        return _resp(400, {"error": str(e)})
    try:
        jobs.consume_daily_slot(table, now)
    except jobs.CapExceeded:
        return _resp(429, {"error": "The demo has reached its daily limit of questions. "
                                    "Please come back tomorrow (it resets at midnight UTC)."})
    item = jobs.new_job(question, mode, now)
    table.put_item(Item=item)
    job_id = jobs.job_id_of(item)
    try:
        invoke_agent(job_id)
    except Exception as e:
        jobs.set_error(table, job_id, jobs.safe_error_message(e))
        return _resp(502, {"error": "Could not start the agent. Please try again."})
    return _resp(202, {"job_id": job_id})


def handle_get(event: dict, table) -> dict:
    job_id = jobs.parse_job_id((event.get("pathParameters") or {}).get("id"))
    item = jobs.get_job(table, job_id) if job_id else None
    if not item:
        return _resp(404, {"error": "Unknown job."})
    return _resp(200, jobs.public_job(item))


def handler(event, context):
    route = event.get("routeKey") or ""
    if route == "POST /ask":
        def invoke(job_id: str) -> None:
            _get_lambda().invoke(FunctionName=os.environ["AGENT_FUNCTION"], InvocationType="Event",
                                 Payload=json.dumps({"job_id": job_id}).encode())
        return handle_ask(event, _get_table(), invoke)
    if route == "GET /jobs/{id}":
        return handle_get(event, _get_table())
    return _resp(404, {"error": "Not found."})
