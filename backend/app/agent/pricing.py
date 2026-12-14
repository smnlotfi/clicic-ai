import logging

logger = logging.getLogger(__name__)

# Fallback pricing per 1M tokens (input_usd, output_usd) when LiteLLM has no entry
MODEL_PRICE_OVERRIDES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "openai/gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "openai/gpt-4o": (2.50, 10.00),
}


def compute_cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    litellm_response=None,
) -> float:
    if litellm_response is not None:
        try:
            import litellm
            cost = litellm.completion_cost(completion_response=litellm_response)
            if cost is not None and cost > 0:
                return round(float(cost), 6)
        except Exception:
            pass

    rates = MODEL_PRICE_OVERRIDES.get(model) or MODEL_PRICE_OVERRIDES.get(model.split("/")[-1])
    if rates is None:
        return 0.0
    in_rate, out_rate = rates
    total = (prompt_tokens / 1_000_000) * in_rate + (completion_tokens / 1_000_000) * out_rate
    return round(total, 6)
