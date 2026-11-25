"""Shared NVIDIA NIM access: both API keys, one rate limiter per key.

The free tier allows ~40 requests/min per key, across all models, so chat and
embedding calls must share the same limiter. Calls rotate between the keys.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

from dotenv import load_dotenv

load_dotenv()

BASE = "https://integrate.api.nvidia.com/v1"


class RateLimiter:
    """At most `per_minute` calls on average, thread-safe. `burst` calls may go
    out at once (so parallel shards really run together); the average rate
    still holds because each call pushes the schedule forward by one gap."""

    def __init__(self, per_minute: int, burst: int = 1):
        self.gap = 60.0 / per_minute
        self.burst = burst
        self.next_ok = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            # credit at most `burst` unused slots, never more
            self.next_ok = max(self.next_ok, now - (self.burst - 1) * self.gap)
            start = max(now, self.next_ok)
            self.next_ok += self.gap
        time.sleep(max(0.0, start - time.monotonic()))


class _KeyPool:
    def __init__(self, per_minute_per_key: int = 38):
        keys = [os.environ[k] for k in ("NVIDIA_API_KEY_1", "NVIDIA_API_KEY_2") if os.environ.get(k)]
        if not keys:
            raise RuntimeError("no NVIDIA_API_KEY_* in .env")
        self.slots = [(k, RateLimiter(per_minute_per_key, burst=3)) for k in keys]
        self.turn = 0
        self.lock = threading.Lock()

    def next(self):
        with self.lock:
            slot = self.slots[self.turn % len(self.slots)]
            self.turn += 1
        return slot


_pool: _KeyPool | None = None
_pool_lock = threading.Lock()


def pool() -> _KeyPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = _KeyPool()
        return _pool


class ContentRejected(RuntimeError):
    """NIM's free endpoints screen inputs; some ordinary filing text trips it (HTTP 422)."""


def post(path: str, payload: dict, timeout: int = 180, retries: int = 6) -> dict:
    """POST to NIM with key rotation, rate limiting and backoff on 429/5xx."""
    body = json.dumps(payload).encode()
    url = path if path.startswith("https://") else f"{BASE}{path}"
    last = None
    for attempt in range(retries):
        key, limiter = pool().next()
        limiter.wait()
        req = urllib.request.Request(url, data=body, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:300]!r}"
            if e.code == 422 and "content safety" in last:
                raise ContentRejected(last) from e
            if e.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"NIM {path} {last}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            last = repr(e)
        time.sleep(min(2 ** attempt, 30))
    raise RuntimeError(f"NIM {path}: gave up after {retries} tries ({last})")
