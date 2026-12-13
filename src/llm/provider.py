"""Optional connection to an AI chat model.

InsightIQ works fully without a model. When one is configured in .env, this
module sends it a system message and a user message and returns its text reply.

Safety rules kept here:
- The key is read from settings, never written to logs, errors or repr().
- Plain http:// is only allowed for a server on this computer (e.g. Ollama),
  so a key is never sent unencrypted over the internet.
- Every call has a timeout and a size cap on the reply.
- The reply is returned as plain text. It is never executed; the caller
  must validate it (SQL goes through the validator like everything else).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlparse

import config

SUPPORTED_PROVIDERS = ("none", "openai_compatible")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
MAX_REPLY_BYTES = 200_000


class LLMError(Exception):
    """The model could not give an answer (not configured, network, bad reply...)."""


class LLMProvider(Protocol):
    """Anything with this method can be used as the model (real API or a test fake)."""

    name: str

    def complete(self, system: str, user: str) -> str: ...


@dataclass(frozen=True)
class LLMStatus:
    """Whether a model is ready, and in plain words why not."""

    enabled: bool
    reason: str


@dataclass(frozen=True)
class OpenAICompatibleProvider:
    """Talks to any chat API that uses the OpenAI request/response format."""

    base_url: str
    model: str
    api_key: str = field(default="", repr=False)  # repr=False: never printed
    timeout_seconds: float = 20.0
    name: str = "openai_compatible"

    def complete(self, system: str, user: str) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "temperature": 0,  # same question -> (nearly) same answer
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(f"{self.base_url}/chat/completions", data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_REPLY_BYTES + 1)
        except urllib.error.HTTPError as error:
            # Only the status code: the response body could echo our request.
            raise LLMError(f"The AI service answered with HTTP {error.code}.") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise LLMError(f"Could not reach the AI service ({type(reason).__name__}).") from None
        if len(raw) > MAX_REPLY_BYTES:
            raise LLMError("The AI service sent a reply that was too large.")
        try:
            text = json.loads(raw)["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("The AI service sent a reply in an unexpected format.") from None
        if not isinstance(text, str) or not text.strip():
            raise LLMError("The AI service sent an empty reply.")
        return text


def check_settings(
    provider: str = config.LLM_PROVIDER,
    base_url: str = config.LLM_BASE_URL,
    model: str = config.LLM_MODEL,
    api_key: str = config.LLM_API_KEY,
) -> LLMStatus:
    """Explain whether the settings are complete and safe, without calling the API."""
    if provider == "none":
        return LLMStatus(False, "No AI model is configured (INSIGHTIQ_LLM_PROVIDER=none).")
    if provider not in SUPPORTED_PROVIDERS:
        return LLMStatus(
            False, f"Unknown INSIGHTIQ_LLM_PROVIDER '{provider}'. Use one of: {', '.join(SUPPORTED_PROVIDERS)}."
        )
    if not base_url or not model:
        return LLMStatus(False, "INSIGHTIQ_LLM_BASE_URL and INSIGHTIQ_LLM_MODEL must both be set.")
    url = urlparse(base_url)
    if url.scheme not in ("http", "https") or not url.hostname:
        return LLMStatus(False, "INSIGHTIQ_LLM_BASE_URL must be a full URL starting with https://.")
    if url.scheme == "http" and url.hostname not in LOCAL_HOSTS:
        return LLMStatus(False, "Use https:// for remote AI services (plain http:// is only allowed for localhost).")
    if not api_key and url.hostname not in LOCAL_HOSTS:
        return LLMStatus(False, "INSIGHTIQ_LLM_API_KEY is empty (only a local server can work without a key).")
    return LLMStatus(True, f"Model '{model}' at {url.hostname}.")


def get_provider() -> tuple[LLMProvider | None, LLMStatus]:
    """Return the configured model, or None plus the reason it is off."""
    status = check_settings()
    if not status.enabled:
        return None, status
    provider = OpenAICompatibleProvider(
        base_url=config.LLM_BASE_URL,
        model=config.LLM_MODEL,
        api_key=config.LLM_API_KEY,
        timeout_seconds=config.LLM_TIMEOUT_SECONDS,
    )
    return provider, status


if __name__ == "__main__":
    provider, status = get_provider()
    print("AI model enabled:", status.enabled)
    print("Reason:", status.reason)
    if provider is not None:
        print("Provider:", provider)
