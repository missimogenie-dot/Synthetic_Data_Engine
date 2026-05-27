"""
Provider adapter layer for the Synthetic Data Engine.

All model clients implement BaseModelClient.complete_json() and return
a parsed tool call dict — the Agent class never needs to know which
provider it is talking to.

Supported providers:
  - OpenAIClient   (OpenAI and any OpenAI-compatible endpoint)
  - AnthropicClient
  - GeminiClient
  - DeepSeekClient
  - XAIClient
  - MistralClient
  - CohereClient

Usage:
    client = get_client("A")   # reads SDE_PROVIDER_A from environment
    tool_call = client.complete_json(
        model="...",
        system_prompt="...",
        user_prompt="...",
    )
"""

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Optional

logger = logging.getLogger(__name__)


class ModelAPIError(RuntimeError):
    """Provider API call failed."""


class RateLimitError(ModelAPIError):
    """Provider rate limit persisted after retries."""


class ModelResponseError(RuntimeError):
    """Provider returned no valid JSON tool call after repair."""


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _post_json(url: str, payload: dict, headers: dict, timeout_seconds: int, provider_name: str) -> dict:
    """POST JSON with shared 429 retry/backoff handling."""
    body = json.dumps(payload).encode("utf-8")
    retries = _env_int("SDE_RATE_LIMIT_RETRIES", 3)
    backoff = _env_int("SDE_RATE_LIMIT_BACKOFF_SECONDS", 20)

    for attempt in range(retries + 1):
        request = urllib.request.Request(
            url,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code == 429 and attempt < retries:
                wait_seconds = backoff * (attempt + 1)
                logger.warning(
                    "%s rate limited; retry %s/%s in %ss",
                    provider_name,
                    attempt + 1,
                    retries,
                    wait_seconds,
                )
                time.sleep(wait_seconds)
                continue
            if exc.code == 429:
                raise RateLimitError(
                    f"{provider_name} rate limited after {retries + 1} attempts: {detail}"
                ) from exc
            raise ModelAPIError(f"{provider_name} API error {exc.code}: {detail}") from exc

    raise RateLimitError(f"{provider_name} rate limited after {retries + 1} attempts")


def _repair_prompt(original_user_prompt: str, previous_content: str) -> str:
    return (
        "Your previous response was not a valid JSON tool call.\n"
        "Return only valid JSON with this exact shape:\n"
        '{"tool": "tool_name", "parameters": {"key": "value"}}\n\n'
        "Original task/perception:\n"
        f"{original_user_prompt}\n\n"
        "Previous invalid response:\n"
        f"{previous_content or '[empty response]'}"
    )


def _parse_or_repair(content: str, repair_call, provider_name: str) -> dict:
    try:
        return parse_json_tool_call(content or "")
    except ValueError as exc:
        logger.warning("%s json_repair_needed: %s", provider_name, str(exc).splitlines()[0])

    repaired_content = repair_call()
    try:
        parsed = parse_json_tool_call(repaired_content or "")
    except ValueError as exc:
        raise ModelResponseError(
            f"{provider_name} returned invalid JSON after repair: {str(exc).splitlines()[0]}"
        ) from exc

    parsed["_repair"] = "json_repair_needed"
    return parsed


# ---------------------------------------------------------------------------
# Shared JSON parser (used by all providers)
# ---------------------------------------------------------------------------

def parse_json_tool_call(content: str) -> dict:
    """
    Parse a model response that should contain one JSON tool call object.
    Handles markdown code fences and extracts JSON from surrounding text.
    """
    stripped = (content or "").strip()

    # Strip markdown fences if present
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped)
        stripped = stripped.strip()

    # Try direct parse first
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        # Fall back to extracting first JSON object from text
        match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
        if not match:
            raise ValueError(f"Model did not return parseable JSON:\n{content}")
        parsed = json.loads(match.group(0))

    if not isinstance(parsed, dict) or "tool" not in parsed:
        raise ValueError(f"Model JSON must include a 'tool' field:\n{content}")

    parsed.setdefault("parameters", {})
    return parsed


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------

class BaseModelClient(ABC):
    """
    Provider-agnostic interface. Every provider adapter implements this.
    The Agent class only ever calls complete_json() and never touches
    provider-specific details.
    """

    @abstractmethod
    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> dict:
        """
        Send a prompt to the model and return a parsed JSON tool call dict.

        Returns:
            {"tool": "tool_name", "parameters": {...}}
        """
        ...


# ---------------------------------------------------------------------------
# OpenAI provider (also handles any OpenAI-compatible endpoint)
# ---------------------------------------------------------------------------

class OpenAIClient(BaseModelClient):
    """
    OpenAI chat completions client.
    Also works with any OpenAI-compatible endpoint (set OPENAI_BASE_URL).

    Required env vars:
        OPENAI_API_KEY

    Optional env vars:
        OPENAI_BASE_URL  (default: https://api.openai.com/v1)
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_seconds: int = 60,
    ):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.base_url = (
            base_url
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).rstrip("/")
        self.timeout_seconds = timeout_seconds

        if not self.api_key:
            raise RuntimeError(
                "Missing OPENAI_API_KEY. Set it in your environment or .env file."
            )

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> dict:
        payload = self._payload(model, system_prompt, user_prompt, max_tokens)
        data = _post_json(
            f"{self.base_url}/chat/completions",
            payload,
            self._headers(),
            self.timeout_seconds,
            "OpenAI",
        )
        content = self._extract_content(data)
        logger.debug("OpenAI raw response: %s", content)
        return _parse_or_repair(
            content,
            lambda: self._extract_content(_post_json(
                f"{self.base_url}/chat/completions",
                self._payload(model, system_prompt, _repair_prompt(user_prompt, content), max_tokens),
                self._headers(),
                self.timeout_seconds,
                "OpenAI",
            )),
            "OpenAI",
        )

    def _payload(self, model: str, system_prompt: str, user_prompt: str, max_tokens: int) -> dict:
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            "max_completion_tokens": max_tokens,
        }

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type":  "application/json",
        }

    def _extract_content(self, data: dict) -> str:
        return data["choices"][0]["message"].get("content") or ""


# ---------------------------------------------------------------------------
# OpenAI-compatible providers
# ---------------------------------------------------------------------------

class OpenAICompatibleClient(BaseModelClient):
    """
    Generic chat completions client for providers with OpenAI-style APIs.

    Most compatible providers still use max_tokens, while OpenAI reasoning/chat
    models in this harness use max_completion_tokens via OpenAIClient.
    """

    provider_name = "OpenAI-compatible"

    def __init__(
        self,
        *,
        api_key_env: str,
        base_url: str,
        api_key: Optional[str] = None,
        timeout_seconds: int = 60,
        token_field: str = "max_tokens",
    ):
        self.api_key = api_key or os.getenv(api_key_env)
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.token_field = token_field
        self.api_key_env = api_key_env

        if not self.api_key:
            raise RuntimeError(
                f"Missing {api_key_env}. Set it in your environment or .env file."
            )

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> dict:
        payload = self._payload(model, system_prompt, user_prompt, max_tokens)
        data = _post_json(
            f"{self.base_url}/chat/completions",
            payload,
            self._headers(),
            self.timeout_seconds,
            self.provider_name,
        )
        content = self._extract_content(data)
        logger.debug("%s raw response: %s", self.provider_name, content)
        return _parse_or_repair(
            content,
            lambda: self._extract_content(_post_json(
                f"{self.base_url}/chat/completions",
                self._payload(model, system_prompt, _repair_prompt(user_prompt, content), max_tokens),
                self._headers(),
                self.timeout_seconds,
                self.provider_name,
            )),
            self.provider_name,
        )

    def _payload(self, model: str, system_prompt: str, user_prompt: str, max_tokens: int) -> dict:
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            self.token_field: max_tokens,
        }

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type":  "application/json",
        }

    def _extract_content(self, data: dict) -> str:
        return data["choices"][0]["message"].get("content") or ""


class GeminiClient(OpenAICompatibleClient):
    """Google Gemini via the Gemini OpenAI compatibility endpoint."""

    provider_name = "Gemini"

    def __init__(self):
        super().__init__(
            api_key_env="GEMINI_API_KEY",
            base_url=os.getenv(
                "GEMINI_BASE_URL",
                "https://generativelanguage.googleapis.com/v1beta/openai",
            ),
        )


class DeepSeekClient(OpenAICompatibleClient):
    """DeepSeek chat completions client."""

    provider_name = "DeepSeek"

    def __init__(self):
        super().__init__(
            api_key_env="DEEPSEEK_API_KEY",
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )


class XAIClient(OpenAICompatibleClient):
    """xAI/Grok chat completions client."""

    provider_name = "xAI"

    def __init__(self):
        super().__init__(
            api_key_env="XAI_API_KEY",
            base_url=os.getenv("XAI_BASE_URL", "https://api.x.ai/v1"),
        )


class MistralClient(OpenAICompatibleClient):
    """Mistral chat completions client."""

    provider_name = "Mistral"

    def __init__(self):
        super().__init__(
            api_key_env="MISTRAL_API_KEY",
            base_url=os.getenv("MISTRAL_BASE_URL", "https://api.mistral.ai/v1"),
        )


# ---------------------------------------------------------------------------
# Anthropic provider
# ---------------------------------------------------------------------------

class AnthropicClient(BaseModelClient):
    """
    Anthropic messages API client.

    Key differences from OpenAI:
      - Auth header:    x-api-key  (not Authorization: Bearer)
      - System prompt:  separate top-level field (not inside messages)
      - Response path:  content[0].text  (not choices[0].message.content)
      - API version:    requires anthropic-version header

    Required env vars:
        ANTHROPIC_API_KEY

    Optional env vars:
        ANTHROPIC_BASE_URL  (default: https://api.anthropic.com)
        ANTHROPIC_VERSION   (default: 2023-06-01)
    """

    DEFAULT_BASE_URL = "https://api.anthropic.com"
    DEFAULT_VERSION  = "2023-06-01"

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        version: Optional[str] = None,
        timeout_seconds: int = 60,
    ):
        self.api_key  = api_key  or os.getenv("ANTHROPIC_API_KEY")
        self.base_url = (base_url or os.getenv("ANTHROPIC_BASE_URL") or self.DEFAULT_BASE_URL).rstrip("/")
        self.version  = version  or os.getenv("ANTHROPIC_VERSION") or self.DEFAULT_VERSION
        self.timeout_seconds = timeout_seconds

        if not self.api_key:
            raise RuntimeError(
                "Missing ANTHROPIC_API_KEY. Set it in your environment or .env file."
            )

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> dict:
        # Anthropic puts system prompt at the top level, not inside messages
        payload = self._payload(model, system_prompt, user_prompt, max_tokens)
        data = _post_json(
            f"{self.base_url}/v1/messages",
            payload,
            self._headers(),
            self.timeout_seconds,
            "Anthropic",
        )
        content = self._extract_text(data)
        logger.debug("Anthropic raw response: %s", content)
        return _parse_or_repair(
            content,
            lambda: self._extract_text(_post_json(
                f"{self.base_url}/v1/messages",
                self._payload(model, system_prompt, _repair_prompt(user_prompt, content), max_tokens),
                self._headers(),
                self.timeout_seconds,
                "Anthropic",
            )),
            "Anthropic",
        )

    def _payload(self, model: str, system_prompt: str, user_prompt: str, max_tokens: int) -> dict:
        return {
            "model":      model,
            "system":     system_prompt,
            "messages":   [
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens":  max_tokens,
        }

    def _headers(self) -> dict:
        return {
            "x-api-key":         self.api_key,
            "anthropic-version": self.version,
            "Content-Type":      "application/json",
        }

    def _extract_text(self, data: dict) -> str:
        # Anthropic returns a list of content blocks; first text block is the response
        content_blocks = data.get("content", [])
        text_blocks    = [b["text"] for b in content_blocks if b.get("type") == "text"]
        if not text_blocks:
            logger.warning(
                "Anthropic returned no text content; block types: %s stop_reason=%s",
                [b.get("type") for b in content_blocks if isinstance(b, dict)],
                data.get("stop_reason"),
            )
            return ""
        return text_blocks[0]


# ---------------------------------------------------------------------------
# Cohere provider
# ---------------------------------------------------------------------------

class CohereClient(BaseModelClient):
    """
    Cohere v2 Chat API client.

    Required env vars:
        COHERE_API_KEY

    Optional env vars:
        COHERE_BASE_URL  (default: https://api.cohere.com)
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_seconds: int = 60,
    ):
        self.api_key = api_key or os.getenv("COHERE_API_KEY")
        self.base_url = (base_url or os.getenv("COHERE_BASE_URL") or "https://api.cohere.com").rstrip("/")
        self.timeout_seconds = timeout_seconds

        if not self.api_key:
            raise RuntimeError(
                "Missing COHERE_API_KEY. Set it in your environment or .env file."
            )

    def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 500,
    ) -> dict:
        payload = self._payload(model, system_prompt, user_prompt, max_tokens)
        data = _post_json(
            f"{self.base_url}/v2/chat",
            payload,
            self._headers(),
            self.timeout_seconds,
            "Cohere",
        )
        content = self._extract_text(data)
        logger.debug("Cohere raw response: %s", content)
        return _parse_or_repair(
            content,
            lambda: self._extract_text(_post_json(
                f"{self.base_url}/v2/chat",
                self._payload(model, system_prompt, _repair_prompt(user_prompt, content), max_tokens),
                self._headers(),
                self.timeout_seconds,
                "Cohere",
            )),
            "Cohere",
        )

    def _payload(self, model: str, system_prompt: str, user_prompt: str, max_tokens: int) -> dict:
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            "max_tokens": max_tokens,
        }

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type":  "application/json",
        }

    def _extract_text(self, data: dict) -> str:
        message = data.get("message", {})
        content = message.get("content", [])
        text_parts = []

        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text_parts.append(block.get("text", ""))

        if text_parts:
            return "\n".join(text_parts)

        if isinstance(data.get("text"), str):
            return data["text"]

        logger.warning("Cohere returned no text content")
        return ""


# ---------------------------------------------------------------------------
# Provider factory
# ---------------------------------------------------------------------------

def get_client(agent_id: str) -> BaseModelClient:
    """
    Instantiate the correct provider client for an agent.

    Reads from environment:
        SDE_PROVIDER_A  or  SDE_PROVIDER_B

    Defaults to "openai" if not set.

    Example .env:
        SDE_PROVIDER_A=openai
        SDE_PROVIDER_B=anthropic
    """
    provider = os.getenv(f"SDE_PROVIDER_{agent_id}", "openai").lower().strip()

    if provider == "anthropic":
        logger.info("Agent %s using AnthropicClient", agent_id)
        return AnthropicClient()
    elif provider == "openai":
        logger.info("Agent %s using OpenAIClient", agent_id)
        return OpenAIClient()
    elif provider in ("gemini", "google"):
        logger.info("Agent %s using GeminiClient", agent_id)
        return GeminiClient()
    elif provider == "deepseek":
        logger.info("Agent %s using DeepSeekClient", agent_id)
        return DeepSeekClient()
    elif provider in ("grok", "xai"):
        logger.info("Agent %s using XAIClient", agent_id)
        return XAIClient()
    elif provider == "mistral":
        logger.info("Agent %s using MistralClient", agent_id)
        return MistralClient()
    elif provider == "cohere":
        logger.info("Agent %s using CohereClient", agent_id)
        return CohereClient()
    else:
        raise RuntimeError(
            f"Unknown provider '{provider}' for agent {agent_id}. "
            f"Set SDE_PROVIDER_{agent_id} to one of: "
            "openai, anthropic, gemini, deepseek, grok, xai, mistral, cohere."
        )
