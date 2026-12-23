"""Shared Gemini ``generateContent`` JSON transport.

Used by both moderation (fail-closed) and grounded AI (fallback-on-error).
The API key is sent in a header, never in the URL, and logs contain only
status codes/error class names, never prompts, responses or credentials.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_BLOCKED_FINISH_REASONS = frozenset(
    {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}
)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


class GeminiClientError(RuntimeError):
    """Gemini did not return usable JSON (missing key, transport or schema)."""


class GeminiBlockedError(GeminiClientError):
    """Gemini refused/blocked the prompt or candidate on safety grounds."""


def parse_gemini_json_payload(payload: object) -> dict[str, Any]:
    """Extract one strict JSON object from a ``generateContent`` response."""
    if not isinstance(payload, dict):
        raise GeminiClientError("Gemini provider returned invalid JSON.")
    prompt_feedback = payload.get("promptFeedback")
    if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
        raise GeminiBlockedError("Gemini blocked the prompt.")

    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise GeminiClientError("Gemini provider returned no candidates.")
    first = candidates[0]
    if not isinstance(first, dict):
        raise GeminiClientError("Gemini provider returned an invalid candidate.")
    finish_reason = first.get("finishReason")
    if finish_reason in _BLOCKED_FINISH_REASONS:
        raise GeminiBlockedError("Gemini blocked the candidate.")

    content = first.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    text_value: str | None = None
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                text_value = part["text"]
                break
    if text_value is None:
        if finish_reason == "SAFETY":
            raise GeminiBlockedError("Gemini blocked the candidate.")
        raise GeminiClientError("Gemini provider returned no text.")

    raw = text_value.strip()
    fence_match = _CODE_FENCE_RE.match(raw)
    if fence_match:
        raw = fence_match.group(1).strip()
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise GeminiClientError("Gemini provider returned malformed JSON.") from exc
    if not isinstance(data, dict):
        raise GeminiClientError("Gemini provider result must be a JSON object.")
    return data


class GeminiJsonClient:
    """Small async client with bounded retries for transient failures."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        timeout_seconds: float,
        max_retries: int,
        label: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._model = model.strip() or "gemini-2.0-flash"
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout_seconds)
        self._max_retries = max(0, int(max_retries))
        self._label = label
        self._transport = transport

    def _endpoint(self) -> str:
        return f"{self._base_url}/models/{self._model}:generateContent"

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_text: str,
        response_schema: dict[str, Any],
        temperature: float = 0,
    ) -> dict[str, Any]:
        if not self._api_key:
            logger.debug("Gemini %s provider called without an API key", self._label)
            raise GeminiClientError(
                f"Gemini {self._label} provider is not configured (missing API key)."
            )
        attempts = self._max_retries + 1
        headers = {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_text}],
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
                "responseSchema": response_schema,
            },
        }
        last_status: int | None = None
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            for attempt in range(1, attempts + 1):
                try:
                    response = await client.post(
                        self._endpoint(), headers=headers, json=body
                    )
                except httpx.HTTPError as exc:
                    logger.warning(
                        "Gemini %s transport error (%s), attempt %s/%s",
                        self._label,
                        type(exc).__name__,
                        attempt,
                        attempts,
                    )
                    if attempt < attempts:
                        await asyncio.sleep(min(0.25 * (2 ** (attempt - 1)), 1.0))
                        continue
                    raise GeminiClientError(
                        f"Gemini {self._label} provider request failed."
                    ) from exc

                if response.status_code in _TRANSIENT_STATUS_CODES:
                    last_status = response.status_code
                    logger.warning(
                        "Gemini %s transient HTTP %s, attempt %s/%s",
                        self._label,
                        response.status_code,
                        attempt,
                        attempts,
                    )
                    if attempt < attempts:
                        await asyncio.sleep(min(0.25 * (2 ** (attempt - 1)), 1.0))
                        continue
                    raise GeminiClientError(
                        f"Gemini {self._label} provider returned "
                        f"HTTP {response.status_code}."
                    )
                if not 200 <= response.status_code < 300:
                    logger.error(
                        "Gemini %s rejected request with HTTP %s",
                        self._label,
                        response.status_code,
                    )
                    raise GeminiClientError(
                        f"Gemini {self._label} provider returned "
                        f"HTTP {response.status_code}."
                    )
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise GeminiClientError(
                        "Gemini provider returned invalid JSON."
                    ) from exc
                return parse_gemini_json_payload(payload)
        # The loop always returns or raises; this satisfies type checkers.
        raise GeminiClientError(
            f"Gemini {self._label} provider request failed (last status {last_status})."
        )
