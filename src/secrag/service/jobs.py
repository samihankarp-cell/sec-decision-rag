"""Job bookkeeping shared by both Lambdas: validation, the daily cap, DynamoDB reads/writes.

Everything takes the DynamoDB table as an argument (a boto3 Table, or a fake in the tests), so
nothing here needs the network or boto3 itself.

Table `secrag-jobs`, hash key `pk`:
  job items      pk = "job#<uuid>"     status, question, mode, created_at, steps[], result, error, ttl
  daily counters pk = "cap#YYYY-MM-DD" count, ttl
"""
import json
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

DAILY_CAP = 50
JOB_TTL_SECONDS = 24 * 3600
MAX_QUESTION_CHARS = 500
MODES = {"careful": "D4", "always": "D1"}   # website mode -> decider config


class ValidationError(ValueError):
    pass


class CapExceeded(Exception):
    pass


# ---- validation -----------------------------------------------------------------------------------
def validate_ask(body) -> tuple[str, str]:
    """body: the decoded JSON. Returns (question, mode) or raises ValidationError."""
    if not isinstance(body, dict):
        raise ValidationError("Send a JSON object like {\"question\": \"...\", \"mode\": \"careful\"}.")
    q = body.get("question")
    if not isinstance(q, str):
        raise ValidationError("\"question\" must be text.")
    q = q.strip()
    if not 1 <= len(q) <= MAX_QUESTION_CHARS:
        raise ValidationError(f"\"question\" must be 1 to {MAX_QUESTION_CHARS} characters.")
    mode = body.get("mode")
    if mode not in MODES:
        raise ValidationError("\"mode\" must be \"careful\" or \"always\".")
    return q, mode


def parse_job_id(raw) -> str | None:
    """The canonical uuid4 string, or None if raw is not one."""
    try:
        u = uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError):
        return None
    return str(u) if u.version == 4 else None


# ---- DynamoDB value helpers (boto3 resources want Decimal, not float) ---------------------------------
def to_ddb(v):
    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: to_ddb(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [to_ddb(x) for x in v]
    return v


def from_ddb(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {k: from_ddb(x) for k, x in v.items()}
    if isinstance(v, list):
        return [from_ddb(x) for x in v]
    return v


def _error_code(exc: Exception) -> str | None:
    return ((getattr(exc, "response", None) or {}).get("Error") or {}).get("Code")


# ---- daily cap ----------------------------------------------------------------------------------------
def cap_key(now: float | None = None) -> str:
    d = datetime.fromtimestamp(time.time() if now is None else now, tz=timezone.utc)
    return "cap#" + d.strftime("%Y-%m-%d")


def consume_daily_slot(table, now: float | None = None, cap: int = DAILY_CAP) -> int:
    """Atomically count one question against today's global cap (UTC date).
    Returns the new count, or raises CapExceeded. One conditional UpdateItem: no read-then-write race."""
    now = time.time() if now is None else now
    try:
        res = table.update_item(
            Key={"pk": cap_key(now)},
            UpdateExpression="ADD #c :one SET #t = :ttl",
            ConditionExpression="attribute_not_exists(#c) OR #c < :cap",
            ExpressionAttributeNames={"#c": "count", "#t": "ttl"},
            ExpressionAttributeValues={":one": 1, ":cap": cap, ":ttl": int(now) + 3 * 24 * 3600},
            ReturnValues="UPDATED_NEW",
        )
    except Exception as e:  # botocore ClientError
        if _error_code(e) == "ConditionalCheckFailedException":
            raise CapExceeded() from e
        raise
    return int(from_ddb(res["Attributes"]["count"]))


# ---- job items ----------------------------------------------------------------------------------------
def new_job(question: str, mode: str, now: float | None = None, job_id: str | None = None) -> dict:
    now = time.time() if now is None else now
    return {
        "pk": "job#" + (job_id or str(uuid.uuid4())),
        "status": "queued",
        "question": question,
        "mode": mode,
        "created_at": datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "steps": [],
        "ttl": int(now) + JOB_TTL_SECONDS,
    }


def job_id_of(item: dict) -> str:
    return item["pk"].split("#", 1)[1]


def get_job(table, job_id: str) -> dict | None:
    item = table.get_item(Key={"pk": "job#" + job_id}).get("Item")
    return from_ddb(item) if item else None


def public_job(item: dict) -> dict:
    """What GET /jobs/{id} returns."""
    out = {"job_id": job_id_of(item), "status": item["status"], "steps": item.get("steps", [])}
    if item["status"] == "done":
        out["result"] = item.get("result")
    if item["status"] == "error":
        out["error"] = item.get("error", "Something went wrong.")
    return out


def set_running(table, job_id: str) -> None:
    table.update_item(
        Key={"pk": "job#" + job_id},
        UpdateExpression="SET #s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": "running"},
    )


def append_step(table, job_id: str, step: dict) -> None:
    table.update_item(
        Key={"pk": "job#" + job_id},
        UpdateExpression="SET steps = list_append(if_not_exists(steps, :empty), :step)",
        ExpressionAttributeValues={":step": [to_ddb(step)], ":empty": []},
    )


def set_done(table, job_id: str, result: dict) -> None:
    table.update_item(
        Key={"pk": "job#" + job_id},
        UpdateExpression="SET #s = :s, #r = :r",
        ExpressionAttributeNames={"#s": "status", "#r": "result"},
        ExpressionAttributeValues={":s": "done", ":r": to_ddb(result)},
    )


def set_error(table, job_id: str, message: str) -> None:
    table.update_item(
        Key={"pk": "job#" + job_id},
        UpdateExpression="SET #s = :s, #e = :e",
        ExpressionAttributeNames={"#s": "status", "#e": "error"},
        ExpressionAttributeValues={":s": "error", ":e": message[:300]},
    )


def safe_error_message(exc: BaseException) -> str:
    """A short message for the visitor: the exception type only, never its text (it could hold a
    connection string or key) and never a stack trace."""
    return f"The agent could not finish this question ({type(exc).__name__}). Please try again."


def json_body(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
