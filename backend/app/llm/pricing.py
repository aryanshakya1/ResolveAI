"""Token pricing table and secret redaction utilities."""

import re

# Approximate USD per 1M tokens (input, output)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "replay-deterministic-v1": (0.0, 0.0),
}

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_\-]{10,}|AIza[0-9A-Za-z_\-]{15,}|Bearer\s+[A-Za-z0-9\-_\.]{15,})"
)


def estimate_cost_usd(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Compute estimated USD cost for a single LLM call."""
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model_name, (0.50, 1.50))
    cost = (prompt_tokens / 1_000_000.0) * in_rate + (completion_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)


def redact_secrets(text: str) -> str:
    """Mask API keys or Bearer tokens before logging or returning error strings."""
    if not text:
        return text
    return _SECRET_PATTERN.sub("[REDACTED_SECRET]", text)
