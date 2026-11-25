"""Embedding clients: NVIDIA NIM and Gemini.

Both return plain lists of floats plus a token count, so cost is tracked the
same way for every model.
"""
import os
import time
from dataclasses import dataclass

from dotenv import load_dotenv

from secrag import nim

load_dotenv()


@dataclass
class EmbedResult:
    vectors: list[list[float]]
    tokens: int


class NimEmbedder:
    """NVIDIA NIM embeddings (shares the 2-key rate limit with NIM chat)."""

    def __init__(self, model: str, dims: int | None = None):
        self.model, self.dims = model, dims

    def embed(self, texts: list[str], input_type: str = "passage") -> EmbedResult:
        payload = {
            "model": self.model,
            "input": texts,
            "input_type": input_type,  # "passage" for chunks, "query" for questions
            "encoding_format": "float",
            "truncate": "END",
        }
        if self.dims:
            payload["dimensions"] = self.dims  # Matryoshka: shorter vectors, same model
        d = nim.post("/embeddings", payload, timeout=120)
        vecs = [row["embedding"] for row in sorted(d["data"], key=lambda x: x["index"])]
        return EmbedResult(vecs, (d.get("usage") or {}).get("prompt_tokens", 0))


class GeminiEmbedder:
    """Tier 1 allows 1M embedding tokens/min. A 64-chunk batch is ~45K tokens,
    so 16 requests/min stays safely under it."""

    def __init__(self, model: str, dims: int, per_minute: int = 16):
        from google import genai
        from google.genai import types

        self.client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        self.types = types
        self.model, self.dims = model, dims
        self.limiter = nim.RateLimiter(per_minute)

    def embed(self, texts: list[str], input_type: str = "passage") -> EmbedResult:
        task = "RETRIEVAL_DOCUMENT" if input_type == "passage" else "RETRIEVAL_QUERY"
        cfg = self.types.EmbedContentConfig(task_type=task, output_dimensionality=self.dims)
        for attempt in range(8):
            self.limiter.wait()
            try:
                resp = self.client.models.embed_content(model=self.model, contents=texts, config=cfg)
                # embed_content returns no token count; estimate at 4 chars/token
                return EmbedResult([e.values for e in resp.embeddings], sum(len(t) for t in texts) // 4)
            except Exception as e:
                if attempt == 7:
                    raise
                # a per-minute quota resets within 60 s
                time.sleep(60 if "429" in str(e) else min(2 ** attempt, 30))
        raise AssertionError("unreachable")
