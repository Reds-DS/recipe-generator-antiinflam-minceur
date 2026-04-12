import anthropic
from google import genai
from google.genai.types import GenerateContentConfig, ImageConfig, Part
from tenacity import retry, stop_after_attempt, wait_exponential

from rich.console import Console

from src.config import settings

console = Console()

# ── Singletons ──────────────────────────────────────────────

_anthropic_client: anthropic.Anthropic | None = None
_google_client: genai.Client | None = None


def _get_anthropic() -> anthropic.Anthropic:
    global _anthropic_client
    if _anthropic_client is None:
        _anthropic_client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _anthropic_client


def _get_google() -> genai.Client:
    global _google_client
    if _google_client is None:
        _google_client = genai.Client(api_key=settings.google_api_key)
    return _google_client


# ── Provider-specific calls ─────────────────────────────────

def _call_anthropic(system: str, user: str, max_tokens: int, thinking_budget: int) -> str:
    client = _get_anthropic()
    message = client.messages.create(
        model=settings.llm_model,
        max_tokens=max_tokens + thinking_budget,
        thinking={"type": "adaptive"},
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    for block in message.content:
        if hasattr(block, "text"):
            return block.text
    raise ValueError("Anthropic response contained no text block.")


def _call_google(system: str, user: str, max_tokens: int, thinking_budget: int) -> str:
    client = _get_google()
    response = client.models.generate_content(
        model=settings.llm_model,
        contents=user,
        config=GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            max_output_tokens=max_tokens + thinking_budget,
        ),
    )
    if response.text is None:
        raise ValueError("Google response contained no text.")
    return response.text


# ── Unified entry point ─────────────────────────────────────

@retry(stop=stop_after_attempt(5), wait=wait_exponential(min=10, max=60))
def create_message(
    system: str,
    user: str,
    max_tokens: int = 4096,
    thinking_budget: int = 8000,
) -> str:
    """Call the configured LLM and return the response text."""
    if settings.llm_provider == "anthropic":
        return _call_anthropic(system, user, max_tokens, thinking_budget)
    return _call_google(system, user, max_tokens, thinking_budget)


# ── Image pipeline helpers ─────────────────────────────────

@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=30, max=120))
def create_message_with_model(
    system: str,
    user: str,
    model: str,
    max_tokens: int = 4096,
    thinking_budget: int = 4000,
) -> str:
    """Call a specific Google model and return response text."""
    client = _get_google()
    response = client.models.generate_content(
        model=model,
        contents=user,
        config=GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            max_output_tokens=max_tokens + thinking_budget,
        ),
    )
    if response.text is None:
        raise ValueError("Google response contained no text.")
    return response.text


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=15, max=90))
def generate_image(prompt: str, model: str, image_size: str = "4K") -> bytes:
    """Generate an image using a Gemini image model. Returns PNG bytes."""
    client = _get_google()
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=ImageConfig(
                image_size=image_size,
                aspect_ratio="1:1",
            ),
        ),
    )
    for part in response.candidates[0].content.parts:
        if part.inline_data is not None:
            return part.inline_data.data
    raise ValueError("Image generation response contained no image data.")


def generate_image_with_fallback(
    prompt: str,
    primary_model: str,
    fallback_model: str,
    image_size: str = "4K",
) -> tuple[bytes, str]:
    """Try primary model, fall back to secondary on failure. Returns (png_bytes, model_used)."""
    try:
        return generate_image(prompt, primary_model, image_size), primary_model
    except Exception:
        console.print(
            f"[yellow]⚠ Modèle principal {primary_model} indisponible, "
            f"basculement vers {fallback_model}[/yellow]"
        )
        return generate_image(prompt, fallback_model, image_size), fallback_model


# ── Batch API helpers ──────────────────────────────────────


def create_batch_job(
    model: str,
    requests: list[dict],
    display_name: str,
) -> object:
    """Submit inline requests to Gemini Batch API. Returns batch job object."""
    client = _get_google()
    return client.batches.create(
        model=model,
        src=requests,
        config={"display_name": display_name},
    )


def poll_batch_job(job_name: str) -> object:
    """Get current status of a batch job."""
    client = _get_google()
    return client.batches.get(name=job_name)


def build_batch_request(
    system: str,
    user: str,
    max_tokens: int,
    thinking_budget: int,
) -> dict:
    """Build a single inline request dict for text-only batch submission."""
    return {
        "contents": [{"parts": [{"text": user}], "role": "user"}],
        "config": {
            "system_instruction": {"parts": [{"text": system}]},
            "response_mime_type": "application/json",
            "max_output_tokens": max_tokens + thinking_budget,
        },
    }


def build_batch_image_request(prompt: str, image_size: str = "2K") -> dict:
    """Build an inline request dict for image generation batch submission."""
    return {
        "contents": [{"parts": [{"text": prompt}], "role": "user"}],
        "config": {
            "response_modalities": ["TEXT", "IMAGE"],
            "image_config": {"image_size": image_size, "aspect_ratio": "1:1"},
        },
    }


# ── Multimodal helpers ─────────────────────────────────────


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=10, max=60))
def create_message_with_image(
    system: str,
    user: str,
    image_bytes: bytes,
    model: str,
    max_tokens: int = 4096,
) -> str:
    """Send text + image to a Google model. Returns response text."""
    client = _get_google()
    image_part = Part.from_bytes(data=image_bytes, mime_type="image/png")
    response = client.models.generate_content(
        model=model,
        contents=[user, image_part],
        config=GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            max_output_tokens=max_tokens,
        ),
    )
    if response.text is None:
        raise ValueError("Google response contained no text.")
    return response.text
