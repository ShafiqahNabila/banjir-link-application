"""Small wrapper around the OpenAI API that always returns validated data."""
import json
import logging
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app import config

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY is not set.")
        _client = OpenAI(api_key=config.OPENAI_API_KEY, timeout=30, max_retries=2)
    return _client


def openai_chat(messages: list[dict]) -> str:
    """Send messages to OpenAI and return the raw text reply (JSON mode)."""
    response = _get_client().chat.completions.create(
        model=config.OPENAI_MODEL,
        messages=messages,
        response_format={"type": "json_object"},
        # Room for the answer (newer "reasoning" models also think inside this budget)
        max_completion_tokens=2000,
    )
    return response.choices[0].message.content or ""


def ask_for(model_class: type[T], messages: list[dict], chat=openai_chat) -> T:
    """Ask the AI and check its answer against the fixed format.
    If the answer is broken, try once more, telling the AI what was wrong."""
    last_error = None
    for _ in range(2):
        raw = chat(messages)
        try:
            return model_class.model_validate(json.loads(raw))
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = exc
            logger.warning("AI answer did not match %s: %s", model_class.__name__, exc)
            messages = messages + [
                {"role": "assistant", "content": raw[:2000]},
                {"role": "user", "content": "That reply was not valid. Reply again with ONLY the JSON object in the exact format described."},
            ]
    raise ValueError(f"AI reply invalid after retry: {last_error}")
