"""List prices for every model the agent calls, in USD per 1M tokens.

User's rule (2026-11-24): every call is priced at the model's published
per-token price, even on the NIM free tier where nothing is charged, so all
configs sit on the same cost chart. Prices checked 2026-11-24; third-party
listings are marked as such and should be re-checked before the final run.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input_per_m: float
    output_per_m: float
    source: str
    note: str = ""


PRICES: dict[str, Price] = {
    "gemini-decision-1": Price(
        0.10, 0.0, "https://ai.google.dev/gemini-api/docs/pricing",
        "output is free; shared input billed once per call"),
    "gemini-2.5-flash": Price(
        0.30, 2.50, "https://ai.google.dev/gemini-api/docs/pricing",
        "Gemini 2.5 Flash paid tier (text/image input, output)"),
    "gemini-3.8-flash": Price(
        0.75, 3.75, "https://ai.google.dev/gemini-api/docs/pricing",
        "Gemini 3.8 Flash paid tier (promo through 2026-12-31)"),
    "mistralai/mistral-large-4-1t-a52b": Price(
        1.36, 4.18, "https://getdeploying.com/llms/mistral-large-4",
        "Mistral first-party list price via aggregator; launch sale (0.68/2.09) ended 2026-10-22"),
    "nvidia/nemotron-3.5-lightning-30b-a3b": Price(
        0.08, 0.20, "https://openrouter.ai/models/nvidia/nemotron-3.5-lightning",
        "OpenRouter list price; other hosts range 0.05-0.10 input"),
    "nvidia/nemotron-3.5-super-vl-120b-a12b": Price(
        0.15, 0.50, "https://computeprices.com/providers/openrouter/models/nemotron-3-5-super-vl",
        "OpenRouter list price (= NVIDIA API); cheapest hosts 0.10/0.40"),
    "nvidia/nemotron-3.5-rerank-8b": Price(
        0.05, 0.0, "https://deepinfra.com/nvidia",
        "DeepInfra list price, per input token"),
    "nvidia/nemotron-3.5-embed-8b": Price(
        0.035, 0.0, "https://deepinfra.com/nvidia/Nemotron-3.5-Embed-8B-BF16/api",
        "DeepInfra list price, text tokens"),
    "nvidia/nemotron-3-ultra-550b-a55b": Price(
        0.50, 2.20, "https://deepinfra.com/nvidia/Nemotron-3-Ultra-550B-A55B",
        "DeepInfra list price (NIM free tier)"),
    "gpt-5.4-mini": Price(
        0.75, 4.50, "https://developers.openai.com/api/docs/models/gpt-5.4-mini",
        "OpenAI list price (checked 2026-11-26); run on OpenAI's free shared-traffic daily allowance"),
    "moonshotai/kimi-k3.1-pro": Price(
        2.00, 10.00, "https://deepinfra.com/moonshotai/Kimi-K3.1-Pro",
        "DeepInfra list price (NIM free tier)"),
}


def cost(model: str, tokens_in: int, tokens_out: int = 0) -> float:
    """USD at list price. Unknown model -> KeyError, never a silent $0."""
    p = PRICES[model]
    return tokens_in * p.input_per_m / 1e6 + tokens_out * p.output_per_m / 1e6
