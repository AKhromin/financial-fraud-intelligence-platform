"""Local extractive agent. Only three distinct evidence keys may cross back into a report."""

import json
from typing import Annotated, Any

import httpx
from pydantic import Field

from fraud_platform.api.schemas import Input

URL = "http://analyst-model:8080/v1/chat/completions"
MODEL = "ffip-qwen"
INSTRUCTIONS = (
    "You help an analyst review synthetic payments. Choose exactly THREE different evidence "
    "keys for the opening brief. The payment and model score are already visible. Prioritise "
    "notable behaviour, prior alerts, conflicting signals and missing evidence. Prefer useful "
    "context to repetition. Use only the keys in the supplied JSON. Return JSON only."
)


class Unavailable(Exception):
    """No usable agent answer. Never label a fallback as a successful agent run."""


class Choice(Input):
    highlights: list[str] = Field(min_length=3, max_length=3)


class Usage(Input):
    prompt_tokens: Annotated[int, Field(strict=True, ge=0)]
    completion_tokens: Annotated[int, Field(strict=True, ge=0)]


def choose(options: dict[str, str]) -> tuple[list[str], Usage]:
    schema = Choice.model_json_schema()
    schema["properties"]["highlights"]["items"]["enum"] = list(options)
    body = {
        "model": MODEL,
        "temperature": 0,
        "seed": 42,
        "max_tokens": 96,
        "messages": [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": json.dumps(options, sort_keys=True)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "brief", "strict": True, "schema": schema},
        },
    }
    try:
        response = httpx.post(URL, json=body, timeout=15, trust_env=False)
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        answer = data["choices"][0]
        ids = Choice.model_validate_json(answer["message"]["content"]).highlights
        if (
            answer["finish_reason"] != "stop"
            or len(set(ids)) != 3
            or not set(ids).issubset(options)
        ):
            raise ValueError("Untrusted selection")
        usage = data["usage"]
        return ids, Usage(
            prompt_tokens=usage["prompt_tokens"], completion_tokens=usage["completion_tokens"]
        )
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise Unavailable("Invalid or unavailable local model") from exc
