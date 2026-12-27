"""Shared Gemini ``generateContent`` JSON transport (and Groq OpenAI-compatible).

Used by both moderation (fail-closed) and grounded AI (fallback-on-error).
The API key is sent in a header, never in the URL, and logs contain only
status codes/error class names, never prompts, responses or credentials.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_BLOCKED_FINISH_REASONS = frozenset(
    {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}
)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)
_DAILY_QUOTA_RE = re.compile(r"per[\s_-]?day|daily", re.IGNORECASE)
_DURATION_SECONDS_RE = re.compile(r"^(\d+(?:\.\d+)?)s$")
_MAX_QUOTA_COOLDOWN_ENTRIES = 64
_MAX_DAILY_QUOTA_COOLDOWN_SECONDS = 24 * 60 * 60.0
# Used only when a confirmed daily-quota 429 omits a usable RetryInfo delay.
_DEFAULT_DAILY_QUOTA_COOLDOWN_SECONDS = 60.0

# Bounded process-local cooldowns keyed by (base_url, model, hashed key).
# Daily quotas are per project/model, so skip known-exhausted calls without
# adding Redis/database infrastructure or retrying every fan request.
_QUOTA_COOLDOWNS: OrderedDict[tuple[str, str, str], float] = OrderedDict()


@dataclass(frozen=True, slots=True)
class GeminiErrorInfo:
    """Safe subset of a Gemini error response; never includes credentials."""

    code: int | None = None
    status: str | None = None
    message: str | None = None
    daily_quota_exhausted: bool = False
    retry_delay_seconds: float | None = None


class GeminiClientError(RuntimeError):
    """Gemini did not return usable JSON (missing key, transport or schema)."""


class GeminiBlockedError(GeminiClientError):
    """Gemini refused/blocked the prompt or candidate on safety grounds."""


class GeminiDailyQuotaExhaustedError(GeminiClientError):
    """Confirmed daily (RPD) quota exhaustion; callers should not retry now."""

    def __init__(
        self, message: str, *, retry_after_seconds: float | None = None
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def reset_gemini_quota_cooldowns() -> None:
    """Clear in-process cooldowns (used by tests for isolation)."""
    _QUOTA_COOLDOWNS.clear()


def _monotonic() -> float:
    return time.monotonic()


def parse_gemini_retry_delay(value: object) -> float | None:
    """Parse Google ``RetryInfo.retryDelay`` (for example ``"5878s"``)."""
    seconds: float
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        seconds = float(value)
    elif isinstance(value, str):
        match = _DURATION_SECONDS_RE.match(value.strip())
        if match is None:
            return None
        seconds = float(match.group(1))
    else:
        return None
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return seconds


def _violation_is_daily_quota(violation: object) -> bool:
    if not isinstance(violation, dict):
        return False
    for field in ("quotaMetric", "quotaId", "description"):
        value = violation.get(field)
        if isinstance(value, str) and _DAILY_QUOTA_RE.search(value):
            return True
    return False


def parse_gemini_error_payload(payload: object) -> GeminiErrorInfo:
    """Safely extract status, quota classification and RetryInfo from an error."""
    if not isinstance(payload, dict):
        return GeminiErrorInfo()
    error = payload.get("error")
    if not isinstance(error, dict):
        return GeminiErrorInfo()
    raw_code = error.get("code")
    code = (
        raw_code
        if isinstance(raw_code, int) and not isinstance(raw_code, bool)
        else None
    )
    raw_status = error.get("status")
    status = (
        raw_status.strip()
        if isinstance(raw_status, str) and raw_status.strip()
        else None
    )
    raw_message = error.get("message")
    message = raw_message if isinstance(raw_message, str) else None

    daily_quota_exhausted = False
    retry_delay_seconds: float | None = None
    details = error.get("details")
    if isinstance(details, list):
        for detail in details:
            if not isinstance(detail, dict):
                continue
            raw_type = detail.get("@type")
            detail_type = raw_type if isinstance(raw_type, str) else ""
            if detail_type.endswith("QuotaFailure"):
                violations = detail.get("violations")
                if isinstance(violations, list) and any(
                    _violation_is_daily_quota(violation) for violation in violations
                ):
                    daily_quota_exhausted = True
            elif detail_type.endswith("RetryInfo") and retry_delay_seconds is None:
                retry_delay_seconds = parse_gemini_retry_delay(detail.get("retryDelay"))
    return GeminiErrorInfo(
        code=code,
        status=status,
        message=message,
        daily_quota_exhausted=daily_quota_exhausted,
        retry_delay_seconds=retry_delay_seconds,
    )


def _response_error_info(response: httpx.Response) -> GeminiErrorInfo:
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return GeminiErrorInfo()
    return parse_gemini_error_payload(payload)


def _daily_quota_cooldown_seconds(retry_delay_seconds: float | None) -> float:
    if retry_delay_seconds is None:
        return _DEFAULT_DAILY_QUOTA_COOLDOWN_SECONDS
    return min(retry_delay_seconds, _MAX_DAILY_QUOTA_COOLDOWN_SECONDS)


def _quota_cooldown_remaining(
    cache_key: tuple[str, str, str],
) -> float | None:
    expires_at = _QUOTA_COOLDOWNS.get(cache_key)
    if expires_at is None:
        return None
    remaining = expires_at - _monotonic()
    if remaining <= 0:
        _QUOTA_COOLDOWNS.pop(cache_key, None)
        return None
    _QUOTA_COOLDOWNS.move_to_end(cache_key)
    return remaining


def _start_quota_cooldown(
    cache_key: tuple[str, str, str], delay_seconds: float
) -> None:
    now = _monotonic()
    expired = [key for key, expires_at in _QUOTA_COOLDOWNS.items() if expires_at <= now]
    for key in expired:
        _QUOTA_COOLDOWNS.pop(key, None)
    _QUOTA_COOLDOWNS[cache_key] = now + delay_seconds
    _QUOTA_COOLDOWNS.move_to_end(cache_key)
    while len(_QUOTA_COOLDOWNS) > _MAX_QUOTA_COOLDOWN_ENTRIES:
        _QUOTA_COOLDOWNS.popitem(last=False)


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
        self._model = model.strip() or "gemini-3.6-flash"
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout_seconds)
        self._max_retries = max(0, int(max_retries))
        self._label = label
        self._transport = transport

    def _endpoint(self) -> str:
        return f"{self._base_url}/models/{self._model}:generateContent"

    def _quota_cooldown_key(self) -> tuple[str, str, str]:
        # Hash the credential so the in-memory key never stores a raw API key.
        key_hash = hashlib.sha256(self._api_key.encode("utf-8")).hexdigest()
        return (self._base_url, self._model, key_hash)

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_text: str,
        response_schema: dict[str, Any],
    ) -> dict[str, Any]:
        if not self._api_key:
            logger.debug("Gemini %s provider called without an API key", self._label)
            raise GeminiClientError(
                f"Gemini {self._label} provider is not configured (missing API key)."
            )
        cooldown_key = self._quota_cooldown_key()
        cooldown_remaining = _quota_cooldown_remaining(cooldown_key)
        if cooldown_remaining is not None:
            logger.warning(
                "Gemini %s provider skipped request during daily quota cooldown",
                self._label,
            )
            raise GeminiDailyQuotaExhaustedError(
                f"Gemini {self._label} provider daily quota is exhausted.",
                retry_after_seconds=cooldown_remaining,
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
            # Gemini 3.6 Flash and newer ignore/deprecate sampling parameters
            # such as temperature; determinism comes from the strict prompt
            # and structured output schema instead.
            "generationConfig": {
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

                if response.status_code == 429:
                    error_info = _response_error_info(response)
                    if error_info.daily_quota_exhausted:
                        cooldown_seconds = _daily_quota_cooldown_seconds(
                            error_info.retry_delay_seconds
                        )
                        _start_quota_cooldown(cooldown_key, cooldown_seconds)
                        logger.warning(
                            "Gemini %s daily quota exhausted (HTTP 429); "
                            "pausing requests for %.0fs",
                            self._label,
                            cooldown_seconds,
                        )
                        raise GeminiDailyQuotaExhaustedError(
                            f"Gemini {self._label} provider daily quota exhausted "
                            "(HTTP 429).",
                            retry_after_seconds=cooldown_seconds,
                        )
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


class GroqJsonClient:
    """Small async client with bounded retries for transient failures.
    Groq provides an OpenAI-compatible endpoint at /v1/chat/completions.
    """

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
        self._model = model.strip() or "allam-2-7b"
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout_seconds)
        self._max_retries = max(0, int(max_retries))
        self._label = label
        self._transport = transport

    def _chat_endpoint(self) -> str:
        return f"{self._base_url}/chat/completions"

    def _quota_cooldown_key(self) -> tuple[str, str, str]:
        # Hash the credential so the in-memory key never stores a raw API key.
        key_hash = hashlib.sha256(self._api_key.encode("utf-8")).hexdigest()
        return (self._base_url, self._model, key_hash)

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_text: str,
        response_schema: dict[str, Any],
    ) -> dict[str, Any]:
        if not self._api_key:
            logger.debug("Groq %s provider called without an API key", self._label)
            raise GeminiClientError(
                f"Groq {self._label} provider is not configured (missing API key)."
            )
        cooldown_key = self._quota_cooldown_key()
        cooldown_remaining = _quota_cooldown_remaining(cooldown_key)
        if cooldown_remaining is not None:
            logger.warning(
                "Groq %s provider skipped request during daily quota cooldown",
                self._label,
            )
            raise GeminiDailyQuotaExhaustedError(
                f"Groq {self._label} provider daily quota is exhausted.",
                retry_after_seconds=cooldown_remaining,
            )
        attempts = self._max_retries + 1
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        # Groq uses the chat.completions API with a system message merged into
        # the first user message, since it does not support systemInstruction
        # like Gemini does.  We prepend the system prompt to the user text.
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
        }
        last_status: int | None = None
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            for attempt in range(1, attempts + 1):
                try:
                    response = await client.post(
                        self._chat_endpoint(), headers=headers, json=body
                    )
                except httpx.HTTPError as exc:
                    logger.warning(
                        "Groq %s transport error (%s), attempt %s/%s",
                        self._label,
                        type(exc).__name__,
                        attempt,
                        attempts,
                    )
                    if attempt < attempts:
                        await asyncio.sleep(min(0.25 * (2 ** (attempt - 1)), 1.0))
                        continue
                    raise GeminiClientError(
                        f"Groq {self._label} provider request failed."
                    ) from exc

                if response.status_code == 429:
                    # Groq does not always return structured error bodies;
                    # treat 429 as a transient quota issue and raise so the
                    # caller can apply the daily‑quota cooldown machinery.
                    logger.warning(
                        "Groq %s HTTP 429 (rate‑limited), attempt %s/%s",
                        self._label,
                        attempt,
                        attempts,
                    )
                    raise GeminiDailyQuotaExhaustedError(
                        f"Groq {self._label} provider daily quota exhausted "
                        "(HTTP 429).",
                        retry_after_seconds=_DEFAULT_DAILY_QUOTA_COOLDOWN_SECONDS,
                    )
                if response.status_code in _TRANSIENT_STATUS_CODES:
                    last_status = response.status_code
                    logger.warning(
                        "Groq %s transient HTTP %s, attempt %s/%s",
                        self._label,
                        response.status_code,
                        attempt,
                        attempts,
                    )
                    if attempt < attempts:
                        await asyncio.sleep(min(0.25 * (2 ** (attempt - 1)), 1.0))
                        continue
                    raise GeminiClientError(
                        f"Groq {self._label} provider returned "
                        f"HTTP {response.status_code}."
                    )
                if not 200 <= response.status_code < 300:
                    logger.error(
                        "Groq %s rejected request with HTTP %s",
                        self._label,
                        response.status_code,
                    )
                    raise GeminiClientError(
                        f"Groq {self._label} provider returned "
                        f"HTTP {response.status_code}."
                    )
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise GeminiClientError(
                        "Groq provider returned invalid JSON."
                    ) from exc
                # Groq returns {"choices":[{"message":{"content": "...", ...}}]}
                choices = payload.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise GeminiClientError(
                        "Groq provider returned no choices."
                    )
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if not isinstance(content, str):
                    # some Groq models put the content in the message dict
                    msg = choices[0].get("message")
                    if isinstance(msg, dict):
                        content = msg.get("content", "")
                    else:
                        raise GeminiClientError(
                            "Groq provider returned unexpected JSON structure."
                        )
                if not content:
                    raise GeminiClientError(
                        "Groq provider returned empty content."
                    )
                # Groq returns {"choices":[{"delta":{"content":"..."}}]}; extract
                # the content string so callers (moderation or grounded) can validate
                # it with their own Pydantic schemas.
                return content
        # The loop always returns or raises; this satisfies type checkers.
        raise GeminiClientError(
            f"Groq {self._label} provider request failed (last status {last_status})."
        )
