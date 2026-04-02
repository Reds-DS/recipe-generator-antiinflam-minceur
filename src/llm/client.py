import anthropic
from tenacity import retry, stop_after_attempt, wait_exponential

from src.config import settings

_client: anthropic.Anthropic | None = None


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=2, max=10))
def create_message(
    system: str,
    user: str,
    max_tokens: int = 4096,
    thinking_budget: int = 8000,
) -> anthropic.types.Message:
    """Call Claude with extended thinking enabled."""
    client = get_client()
    return client.messages.create(
        model=settings.llm_model,
        max_tokens=max_tokens + thinking_budget,
        thinking={"type": "enabled", "budget_tokens": thinking_budget},
        system=system,
        messages=[{"role": "user", "content": user}],
    )
