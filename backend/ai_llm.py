"""Small client for an OpenAI-compatible chat API that turns request text into drafts.

Configured from the environment (never sent to iOS, never logged):
    AI_API_KEY    required to enable the LLM; without it the demo parser is used
    AI_BASE_URL   default https://api.openai.com/v1 (any OpenAI-compatible API works)
    AI_MODEL      default gpt-6-luna (OpenAI's cheapest current model; enough for short text to JSON)
"""
import os
from typing import Literal
import httpx
from pydantic import BaseModel, Field, ValidationError
from .ai_constraints import ConstraintError

TIMEOUT_SECONDS = 20
MAX_INPUT_CHARS = 2000
MAX_OUTPUT_TOKENS = 800

SYSTEM_PROMPT = """Extract festival scheduling requests from the user's text.
Reply with JSON only: {"drafts": [...]}. Each draft has "type", one of:
required_artist, excluded_artist (field "artist": name as written),
preferred_stage ("stage"), break ("label", "duration_minutes", "start", "end"),
time_window ("start" and/or "end"; "leave by 9 pm" is end "21:00"),
togetherness (no fields), max_walking_time (optional "max_minutes"),
meetup ("location", "time").
All times are 24-hour "HH:MM". Only include requests the user actually made.
If there are none, reply {"drafts": []}."""


class ProviderError(Exception):
    pass


class Draft(BaseModel):
    type: Literal["required_artist", "excluded_artist", "break", "time_window", "preferred_stage", "togetherness", "max_walking_time", "meetup"]
    artist: str | None = None
    stage: str | None = None
    label: str | None = None
    duration_minutes: int | None = None
    start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    location: str | None = None
    max_minutes: int | None = None


class Reply(BaseModel):
    drafts: list[Draft]


def llm_configured():
    return bool(os.getenv("AI_API_KEY"))


def call_chat(text):
    """Send the text to the chat API and return the raw JSON content of the answer."""
    base_url = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
    payload = {
        "model": os.getenv("AI_MODEL", "gpt-6-luna"),
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}],
        "response_format": {"type": "json_object"},
        # Pulling fields out of one sentence needs no reasoning; "none" keeps it fast and cheap.
        "reasoning_effort": "none",
        "max_completion_tokens": MAX_OUTPUT_TOKENS,
    }
    headers = {"Authorization": f"Bearer {os.getenv('AI_API_KEY')}"}
    try:
        response = httpx.post(f"{base_url}/chat/completions", json=payload, headers=headers, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    except httpx.TimeoutException:
        raise ProviderError("request timed out")
    except httpx.HTTPStatusError as error:
        raise ProviderError(f"provider returned HTTP {error.response.status_code}")
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise ProviderError("could not get a usable answer from the provider")


def llm_parse(text):
    """Ask the LLM for drafts and check them against the draft schema."""
    if len(text) > MAX_INPUT_CHARS:
        raise ConstraintError(f"Request is too long for the AI parser (max {MAX_INPUT_CHARS} characters)")
    content = call_chat(text)
    try:
        reply = Reply.model_validate_json(content)
    except ValidationError:
        raise ProviderError("AI answer did not match the expected format")
    return [draft.model_dump(exclude_none=True) for draft in reply.drafts]
