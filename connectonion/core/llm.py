"""
Purpose: Unified LLM provider abstraction with factory pattern for OpenAI, Anthropic, Gemini, Groq, Grok, Mistral, OpenRouter, and OpenOnion
LLM-Note:
  Dependencies: imports from [abc, typing, dataclasses, json, os, base64, openai, anthropic, requests, pathlib, yaml, pydantic, .usage, .exceptions] | imported by [agent.py, llm_do.py, conftest.py] | tested by [tests/unit/test_llm.py, tests/test_llm_do.py, tests/test_real_*.py, tests/unit/test_exceptions.py, tests/unit/test_uniform_provider_errors.py]
  Data flow: Agent/llm_do calls create_llm(model, api_key) → factory routes to provider class → Provider.__init__() validates API key → Agent calls complete(messages, tools) OR structured_complete(messages, output_schema) → provider converts to native format → calls API → parses response → returns LLMResponse(content, tool_calls, raw_response) OR Pydantic model instance
  State/Effects: reads environment variables (OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY/GOOGLE_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY, XAI_API_KEY, OPENONION_API_KEY), then a provider key saved with co env set --secret | reads OPENONION_API_KEY from env / .env / ~/.co/keys.env | makes HTTP requests to LLM APIs | no caching or persistence
  Integration: exposes create_llm(model, api_key), LLM abstract base class, OpenAILLM, AzureLLM, BedrockLLM, AnthropicLLM, GeminiLLM, GroqLLM, GrokLLM, OpenRouterLLM, OpenOnionLLM, LLMResponse, ToolCall dataclasses | providers implement complete() and structured_complete() | OpenAI message format is lingua franca | tool calling uses OpenAI schema converted per-provider
  Performance: openai/anthropic are imported inside the functions that use them, so importing this module does not pay for either SDK | stateless (no caching) | synchronous (no streaming) | default max_tokens=8192 for Anthropic (required) | each call hits API
  Errors: raises ValueError for missing API keys, unknown models, invalid parameters | provider-specific errors bubble up (openai.APIError, anthropic.APIError, etc.) | OpenOnionLLM transforms 402 errors to InsufficientCreditsError with formatted message and typed attributes | Pydantic ValidationError for invalid structured output

Unified LLM provider abstraction layer for ConnectOnion framework.

This module provides a consistent interface for interacting with multiple LLM providers
(OpenAI, Anthropic, Google Gemini, Groq, Grok, Mistral, OpenRouter, and ConnectOnion managed keys)
through a common API.

Architecture Overview
--------------------
The module follows a factory pattern with provider-specific implementations:

1. **Abstract Base Class (LLM)**:
   - Defines the contract all providers must implement
   - Two core methods: complete() for text, structured_complete() for Pydantic models
   - Ensures consistent interface across all providers

2. **Provider Implementations**:
   - OpenAILLM: Native OpenAI API with responses.parse() for structured output
   - AzureLLM: Azure OpenAI chat completions by deployment name
   - BedrockLLM: Amazon Bedrock Runtime Converse
   - AnthropicLLM: Claude API with tool calling workaround for structured output
   - GeminiLLM: Google Gemini with response_schema for structured output
   - GroqLLM: Groq via OpenAI-compatible endpoint
   - GrokLLM: xAI Grok via OpenAI-compatible endpoint
   - MistralLLM: Mistral AI via OpenAI-compatible endpoint
   - OpenRouterLLM: OpenRouter via OpenAI-compatible endpoint
   - OpenOnionLLM: Managed keys using OpenAI-compatible proxy endpoint

3. **Factory Function (create_llm)**:
   - Routes model names to appropriate providers
   - Handles API key initialization
   - Returns configured provider instance

Key Design Decisions
-------------------
- **Structured Output**: Each provider uses its native structured output API when available
  * OpenAI: responses.parse() with text_format parameter
  * Anthropic: Forced tool calling with schema validation
  * Gemini: response_schema with JSON MIME type
  * OpenOnion: Proxies to OpenAI with fallback

- **Tool Calling**: OpenAI format used as the common schema, converted per-provider
  * All providers return ToolCall dataclasses with (name, arguments, id)
  * Enables consistent agent behavior across providers

- **Message Format**: OpenAI's message format (role/content) is the lingua franca
  * Providers convert to their native format internally
  * Simplifies Agent integration

- **Parameter Passing**: **kwargs pattern for runtime parameters
  * temperature, max_tokens, etc. flow through to provider APIs
  * Allows provider-specific features without bloating base interface

Data Flow
---------
Agent/llm_do → create_llm(model) → Provider.__init__(api_key)
           ↓
Provider.complete(messages, tools, **kwargs)
           ↓
Convert messages → Call native API → Parse response
           ↓
Return LLMResponse(content, tool_calls, raw_response)

For structured output:
Provider.structured_complete(messages, output_schema, **kwargs)
           ↓
Use native structured API → Validate with Pydantic
           ↓
Return Pydantic model instance

Dependencies
-----------
- openai: OpenAI and OpenOnion provider implementations
- anthropic: Claude provider implementation
- google.generativeai: Gemini provider implementation
- pydantic: Structured output validation
- requests: OpenOnion authentication checks
- yaml: OpenOnion config file parsing

Integration Points
-----------------
Imported by:
  - agent.py: Agent class uses LLM for reasoning
  - llm_do.py: One-shot function uses LLM directly
  - conftest.py: Test fixtures

Tested by:
  - tests/unit/test_llm.py: Unit tests with mocked APIs
  - tests/unit/test_exceptions.py, tests/unit/test_uniform_provider_errors.py:
    the error translation (402/403/503 → typed errors)
  - tests/e2e/real_api/: real API integration tests, marked real_api

Environment Variables
--------------------
Required (pick one):
  - OPENAI_API_KEY: For OpenAI models
  - ANTHROPIC_API_KEY: For Claude models
  - GEMINI_API_KEY or GOOGLE_API_KEY: For Gemini models
  - OPENONION_API_KEY: For co/ managed keys (from .env or ~/.co/keys.env)
  - AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY: For azure/ deployments
  - AWS credentials or AWS_BEARER_TOKEN_BEDROCK: For bedrock/ models
  - GROQ_API_KEY: For groq/ prefixed models
  - OPENROUTER_API_KEY: For openrouter/ prefixed models
  - OPENROUTER_HTTP_REFERER: Optional attribution header for OpenRouter
  - OPENROUTER_X_TITLE: Optional app title header for OpenRouter
  - XAI_API_KEY: For grok/ prefixed models (xAI)
  - MISTRAL_API_KEY: For mistral/ prefixed models

Optional:
  - OPENONION_DEV: Use localhost:8000 for OpenOnion (development)
  - ENVIRONMENT=development: Same as OPENONION_DEV

Error Handling
-------------
- ValueError: Missing API keys, unknown models, invalid parameters
- Provider-specific errors: Bubble up from native SDKs (openai.APIError, etc.)
- Structured output errors: Pydantic ValidationError if response doesn't match schema

Performance Considerations
-------------------------
- Default max_tokens: 8192 for Anthropic (required), configurable for others
- No caching: Each call is stateless (Agent maintains conversation history)
- No streaming: Currently synchronous only (streaming planned for future)

Example Usage
------------
Basic completion:
    >>> from connectonion.llm import create_llm
    >>> llm = create_llm(model="o4-mini")
    >>> response = llm.complete([{"role": "user", "content": "Hello"}])
    >>> print(response.content)

Structured output:
    >>> from pydantic import BaseModel
    >>> class Answer(BaseModel):
    ...     value: int
    >>> llm = create_llm(model="o4-mini")
    >>> result = llm.structured_complete(
    ...     [{"role": "user", "content": "What is 2+2?"}],
    ...     Answer
    ... )
    >>> print(result.value)  # 4

With tools:
    >>> tools = [{"name": "search", "description": "Search the web", "parameters": {...}}]
    >>> response = llm.complete(messages, tools=tools)
    >>> if response.tool_calls:
    ...     print(response.tool_calls[0].name)  # "search"
"""

import json
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type

logger = logging.getLogger(__name__)
# google-genai not needed - using OpenAI-compatible endpoint instead

import requests
from pydantic import BaseModel


@dataclass
class ToolCall:
    """Represents a tool call from the LLM.

    Attributes:
        name: The function name to call
        arguments: Dict of arguments to pass to the function
        id: Unique identifier for this tool call
        extra_content: Provider-specific metadata (e.g., Gemini 3 thought_signature).
            Must be echoed back in the assistant message for models that require it.
            See: https://ai.google.dev/gemini-api/docs/thinking#openai-sdk
    """
    name: str
    arguments: Dict[str, Any]
    id: str
    extra_content: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        # A model occasionally returns a call with no name. Echoed back as-is,
        # Gemini refuses the whole next request ("Name cannot be empty") and the
        # run dies (#1356). Named, it is just an unknown tool, answered as one.
        if not (self.name or "").strip():
            self.name = "unnamed_tool"


# Import TokenUsage from usage module
from ..backend import backend_url
from ..environment import setting
from .exceptions import (
    InsufficientCreditsError,
    LLMAuthenticationError,
    LLMConnectionError,
    LLMProviderError,
    LLMRateLimitError,
    ModelRetiredError,
    PaidModelRequiredError,
    ProviderServiceError,
    TruncatedResponseError,
)
from .usage import DEFAULT_DIRECT_GEMINI_MODEL, DEFAULT_MODEL, RETIRED_MANAGED_MODELS, TokenUsage, calculate_cost


def _is_paid_account_required(error) -> bool:
    """Whether a 403 is the backend saying this model needs purchased credits."""
    body = getattr(error, 'body', {}) or {}
    detail = body.get('detail', {}) if isinstance(body, dict) else {}
    return isinstance(detail, dict) and detail.get('error') == 'paid_account_required'


def _is_model_retired(error) -> bool:
    """Whether a 410 is the backend saying this model is retired for everyone."""
    body = getattr(error, 'body', {}) or {}
    detail = body.get('detail', {}) if isinstance(body, dict) else {}
    return isinstance(detail, dict) and detail.get('error') == 'model_retired'


# Explicit network bounds for every provider client (#1116).
#
# A scheduled run froze mid-iteration with the upstream socket in CLOSE_WAIT:
# the server had closed its side and the client sat in a read that nothing
# bounded. No error, no exit, killed by hand after 15 minutes. The fix is not
# cleverness, it is that no provider client is ever constructed on implicit
# SDK defaults again — every one carries these numbers, visibly.
#
# READ is 600s because a long non-streaming generation legitimately sends no
# bytes until it finishes; cutting that off would break exactly the runs that
# matter (#1116: "confirm ordinary long model generations are not cut off").
# CONNECT is 20s — generous for proxy/VPN users, far below "looks hung".
#
# The documented upper bound for a stalled upstream is therefore
# (1 + max_retries) x 600s per request: ~30 minutes for the default 2 retries,
# ~60 for OpenOnionLLM's deliberate 5 (transient relay blips used to kill
# whole agent runs; that decision predates this and stands). Bounded and
# typed — a stall now ends in LLMConnectionError, never a silent hang.
LLM_CONNECT_TIMEOUT_SECONDS = 20.0
LLM_READ_TIMEOUT_SECONDS = 600.0
LLM_MAX_RETRIES = 2


def _network_bounds(max_retries: int = LLM_MAX_RETRIES) -> dict:
    """Constructor kwargs no provider client is allowed to omit."""
    import openai

    return {
        "timeout": openai.Timeout(
            LLM_READ_TIMEOUT_SECONDS, connect=LLM_CONNECT_TIMEOUT_SECONDS
        ),
        "max_retries": max_retries,
    }


@dataclass
class LLMResponse:
    """Response from LLM including content, tool calls, and generated images.

    Attributes:
        images: Images the model generated, as data URLs
            ("data:image/png;base64,..."). Empty for every text-only call; only
            image-output models (gemini-*-image*) fill it.
    """
    content: Optional[str]
    tool_calls: List[ToolCall]
    raw_response: Any
    usage: Optional[TokenUsage] = None
    images: List[str] = field(default_factory=list)


def is_image_model(model: str) -> bool:
    """Whether this names a Gemini model whose output is an image.

    The last path segment is what counts, so the provider prefixes in use all
    work: co/gemini-..., openrouter/google/gemini-..., models/gemini-...
    Keyed on the word rather than a list because Google ships image variants
    faster than this table is edited, and a new one should route correctly
    before anyone prices it.
    """
    name = model.split("/")[-1]
    return name.startswith("gemini") and "-image" in name


def _image_url_of(item: Any) -> Optional[str]:
    """The data URL inside one image entry, whichever shape the SDK gave it."""
    image_url = item.get("image_url") if isinstance(item, dict) else getattr(item, "image_url", None)
    if isinstance(image_url, str):
        return image_url
    if isinstance(image_url, dict):
        return image_url.get("url")
    return getattr(image_url, "url", None) if image_url is not None else None


def _extract_images(message: Any) -> List[str]:
    """Generated images from an OpenAI-compatible chat message.

    OpenRouter returns them on `message.images` as
    [{"type": "image_url", "image_url": {"url": "data:..."}}]. Some
    compatible servers put the same parts inside `message.content` instead,
    so both are read. A text reply has neither and yields [].
    """
    images = [url for url in map(_image_url_of, getattr(message, "images", None) or []) if url]
    content = getattr(message, "content", None)
    if isinstance(content, list):
        for part in content:
            kind = part.get("type") if isinstance(part, dict) else getattr(part, "type", None)
            url = _image_url_of(part) if kind == "image_url" else None
            if url:
                images.append(url)
    return images


def _extract_text(message: Any) -> Optional[str]:
    """Plain text of a chat message, joining text parts when content is a list.

    A string (every text-only reply) is returned untouched.
    """
    content = getattr(message, "content", None)
    if not isinstance(content, list):
        return content
    texts = []
    for part in content:
        kind = part.get("type") if isinstance(part, dict) else getattr(part, "type", None)
        if kind != "text":
            continue
        text = part.get("text") if isinstance(part, dict) else getattr(part, "text", None)
        if text:
            texts.append(text)
    return "\n".join(texts) if texts else None


# Base64 openings of the formats an image model returns. images.generate
# hands back bare base64 with no mime type, and gemini-3-pro-image-preview
# produces JPEG, so labelling everything image/png would mislabel it.
_BASE64_SIGNATURES = (("/9j/", "image/jpeg"), ("iVBORw0KGgo", "image/png"),
                      ("UklGR", "image/webp"), ("R0lGOD", "image/gif"))


def _data_url(b64: str) -> str:
    """Wrap bare base64 image bytes as a data URL with the right mime type."""
    mime = next((m for sig, m in _BASE64_SIGNATURES if b64.startswith(sig)), "image/png")
    return f"data:{mime};base64,{b64}"


def _last_user_prompt(messages: List[Dict[str, Any]]) -> str:
    """Text of the last user message: the whole input a single-prompt API takes."""
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            return "\n".join(part.get("text", "") for part in content
                             if isinstance(part, dict) and part.get("type") == "text")
        return content or ""
    return ""


# How providers say "I stopped because I ran out of output tokens":
# OpenAI-shaped APIs use finish_reason "length", Anthropic stop_reason
# "max_tokens" (#1758).
_TRUNCATED_REASONS = ("length", "max_tokens")


def _chat_usage(raw_usage: Any, model: str) -> Optional[TokenUsage]:
    """Usage from a chat.completions response, priced from our table.

    structured_complete() returns only the parsed object, so before this every
    provider threw its usage away and an llm_do(output=...) was free as far as
    anyone could tell (#730).
    """
    if not raw_usage:
        return None
    details = getattr(raw_usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    input_tokens = raw_usage.prompt_tokens or 0
    output_tokens = raw_usage.completion_tokens or 0
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached,
        cost=calculate_cost(model, input_tokens, output_tokens, cached),
    )


class LLM(ABC):
    """Abstract base class for LLM providers."""

    # Usage of the most recent structured_complete(), whose return value is the
    # parsed object and has nowhere to carry it. llm_do reads it to put the
    # call on the running agent's total_cost (#730).
    last_structured_usage: Optional[TokenUsage] = None

    def _refuse_if_truncated(self, reason, usage, content=None) -> None:
        """Raise instead of returning a response cut off at the output limit.

        Checked before tool-call arguments are parsed: a call cut mid-JSON used
        to raise JSONDecodeError first, and the usage that says what the cut-off
        response cost went down with it (#1758). Callers read the reason with
        getattr: a compatible proxy that omits the field cannot be told apart
        from a finished answer, and is not refused for that.
        """
        if reason in _TRUNCATED_REASONS:
            raise TruncatedResponseError(
                getattr(self, "model", "unknown"), reason, usage, content)

    def _call_provider(self, send, base_url: str = ""):
        """Run one provider request and translate its failure to a shared type.

        The same auth failure used to surface three different ways depending on
        the model prefix — openai.AuthenticationError on gpt-*,
        anthropic.AuthenticationError on claude-*, and a bare
        ValueError("Groq API Error: ...") on groq/* — so the only portable
        handler was `except Exception`, which also swallows bugs.

        Every provider goes through here, so `except LLMAuthenticationError`
        means the same thing whichever model was used.

        Translating never costs the original: it is chained as __cause__, so the
        traceback still says what the SDK actually reported.
        """
        import anthropic
        import openai
        model = getattr(self, "model", "unknown")
        try:
            return send()
        except LLMProviderError:
            # Already translated, and by something that knew more than we do
            # here — OpenOnionLLM maps 402 to InsufficientCreditsError. Wrapping
            # it again would bury the specific type under a vaguer one.
            raise
        except (openai.AuthenticationError, openai.PermissionDeniedError,
                anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise LLMAuthenticationError(e, model=model) from e
        except (openai.RateLimitError, anthropic.RateLimitError) as e:
            raise LLMRateLimitError(e, model=model) from e
        except (openai.APITimeoutError, openai.APIConnectionError,
                anthropic.APITimeoutError, anthropic.APIConnectionError) as e:
            raise LLMConnectionError(e, model=model, base_url=base_url) from e
        except (openai.APIStatusError, anthropic.APIStatusError) as e:
            # A status the SDK did not give its own class to is still a provider
            # failure. Map the two that matter and let the rest surface as-is
            # rather than inventing a category for them.
            status = getattr(e, "status_code", None)
            if status == 429:
                raise LLMRateLimitError(e, model=model) from e
            if status in (401, 403):
                raise LLMAuthenticationError(e, model=model) from e
            raise

    @abstractmethod
    def complete(self, messages: List[Dict[str, str]], tools: Optional[List[Dict[str, Any]]] = None) -> LLMResponse:
        """Complete a conversation with optional tool support."""
        pass

    @abstractmethod
    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel]) -> BaseModel:
        """Get structured Pydantic output matching the schema.

        Args:
            messages: Conversation messages in OpenAI format
            output_schema: Pydantic model class defining the expected output structure

        Returns:
            Instance of output_schema with parsed and validated data

        Raises:
            ValueError: If the LLM fails to generate valid structured output
        """
        pass


class OpenAICompatibleLLM(LLM):
    """Explicit custom endpoint; no ambient cloud credentials or price guesses."""

    def __init__(self, model: str, base_url: str, api_key: Optional[str] = None):
        import openai
        from urllib.parse import urlsplit

        url = urlsplit(base_url)
        if url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment:
            raise ValueError("base_url must be an HTTP(S) API base URL without query or fragment")
        if url.username or url.password:
            raise ValueError("Pass credentials via api_key, not inside base_url")
        if not model.strip():
            raise ValueError("A non-empty model name is required")
        self.model = model
        self.base_url = base_url.rstrip("/")
        if not url.path.strip("/"):
            self.base_url += "/v1"
        self.client = openai.OpenAI(
            api_key=api_key or "not-required", base_url=self.base_url,
            **_network_bounds(),
        )

    def complete(self, messages, tools=None, **kwargs) -> LLMResponse:
        if kwargs.get("stream"):
            raise ValueError("Streaming is not supported by complete(); use stream=False")
        if tools:
            kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
        response = self._call_provider(
            lambda: self.client.chat.completions.create(
                model=self.model, messages=messages, **kwargs), base_url=self.base_url)
        if not response.choices:
            raise ValueError("The endpoint returned no completion choices")
        choice = response.choices[0]
        usage = None
        if response.usage:
            usage = TokenUsage(
                input_tokens=response.usage.prompt_tokens or 0,
                output_tokens=response.usage.completion_tokens or 0,
                total_tokens=response.usage.total_tokens or 0,
                cost=0.0,  # Custom endpoint pricing is untracked; local inference has no API fee.
            )
        self._refuse_if_truncated(getattr(choice, "finish_reason", None), usage, choice.message.content)
        if choice.finish_reason == "content_filter":
            raise ValueError("Response incomplete: content_filter")
        message = choice.message
        if getattr(message, "refusal", None):
            raise ValueError(f"Model refused to respond: {message.refusal}")
        tool_calls = self._tool_calls(message)
        if message.content is None and not tool_calls:
            raise ValueError("The endpoint returned neither text nor parsed tool calls")
        return LLMResponse(message.content, tool_calls, response, usage)

    @staticmethod
    def _tool_calls(message):
        from uuid import uuid4

        result = []
        for call in message.tool_calls or []:
            arguments = json.loads(call.function.arguments)
            if not isinstance(arguments, dict):
                raise ValueError("Tool call arguments must be a JSON object")
            result.append(ToolCall(call.function.name, arguments, call.id or f"call_{uuid4().hex}"))
        return result

    def structured_complete(self, messages, output_schema, **kwargs):
        schema = output_schema.model_json_schema()
        # Some compatible servers constrain decoding without putting the schema
        # in the model's prompt. Grammar alone yields valid but uninformed JSON.
        instruction = "Return ONLY JSON matching this schema, using the supplied input:\n" + json.dumps(schema)
        kwargs["response_format"] = {"type": "json_schema", "json_schema": {
            "name": output_schema.__name__, "schema": schema,
        }}
        response = self.complete([{"role": "system", "content": instruction}, *messages], **kwargs)
        self.last_structured_usage = response.usage
        if response.tool_calls or response.content is None:
            raise ValueError("Expected structured text, but the endpoint returned no JSON content")
        return output_schema.model_validate_json(response.content)


class OllamaLLM(OpenAICompatibleLLM):
    """Ollama defaults on the same explicit compatible-endpoint contract."""

    def __init__(self, model: str, api_key: Optional[str] = None, base_url: Optional[str] = None):
        super().__init__(
            model=model.removeprefix("ollama/"),
            base_url=base_url if base_url is not None else os.getenv(
                "OLLAMA_BASE_URL", "http://localhost:11434/v1"),
            api_key=api_key or "ollama",
        )


class OpenAILLM(LLM):
    """OpenAI LLM implementation."""

    def __init__(self, api_key: Optional[str] = None, model: str = "o4-mini", **kwargs):
        import openai
        self.api_key = api_key or setting("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OpenAI API key required. Set OPENAI_API_KEY environment variable or pass api_key parameter.")

        self.client = openai.OpenAI(api_key=self.api_key, **_network_bounds())
        self.model = model

    def complete(self, messages: List[Dict[str, str]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation with optional tool support."""
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **_without_unsupported_temperature(self.model, kwargs)  # max_tokens, temperature, etc.
        }

        if tools:
            api_kwargs["tools"] = [
                tool if "function" in tool else {"type": "function", "function": tool}
                for tool in tools
            ]
            api_kwargs["tool_choice"] = "auto"

        response = self._call_provider(
            lambda: self.client.chat.completions.create(**api_kwargs))
        message = response.choices[0].message

        usage = _chat_usage(getattr(response, "usage", None), self.model)
        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        # Parse tool calls if present
        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments),
                    id=tc.id
                ))

        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            raw_response=response,
            usage=usage,
        )

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using OpenAI's native responses.parse API.

        Uses the new OpenAI responses.parse() endpoint with text_format parameter
        for guaranteed schema adherence.
        """
        response = self.client.responses.parse(
            model=self.model,
            input=messages,
            text_format=output_schema,
            **_without_unsupported_temperature(self.model, kwargs)  # temperature, max_tokens, etc.
        )

        raw_usage = getattr(response, "usage", None)
        if raw_usage:
            details = getattr(raw_usage, "input_tokens_details", None)
            cached = getattr(details, "cached_tokens", 0) or 0
            self.last_structured_usage = TokenUsage(
                input_tokens=raw_usage.input_tokens,
                output_tokens=raw_usage.output_tokens,
                cached_tokens=cached,
                cost=calculate_cost(self.model, raw_usage.input_tokens,
                                    raw_usage.output_tokens, cached),
            )

        # Handle edge cases
        if response.status == "incomplete":
            if response.incomplete_details.reason == "max_output_tokens":
                raise TruncatedResponseError(
                    self.model, "max_output_tokens", self.last_structured_usage)
            elif response.incomplete_details.reason == "content_filter":
                raise ValueError("Response incomplete: content filtered")

        # Check for refusal
        if response.output and len(response.output) > 0:
            first_content = response.output[0].content[0] if response.output[0].content else None
            if first_content and hasattr(first_content, 'type') and first_content.type == "refusal":
                raise ValueError(f"Model refused to respond: {first_content.refusal}")

        # Return the parsed Pydantic object
        return response.output_parsed


class AzureLLM(OpenAILLM):
    """Azure OpenAI chat, addressed by deployment name."""

    def __init__(self, model: str, api_key=None, azure_endpoint=None, base_url=None, api_version=None):
        import openai
        from ..model_providers import AZURE_KEYS, azure_endpoint_from_env

        self.model = model.removeprefix("azure/")
        if not self.model.strip():
            raise ValueError("Azure requires a deployment or model name after azure/")
        endpoint = azure_endpoint or base_url or azure_endpoint_from_env()
        if not endpoint:
            raise ValueError("Azure endpoint required. Set AZURE_OPENAI_ENDPOINT or pass azure_endpoint or base_url.")
        self.api_key = api_key or next((os.environ[k] for k in AZURE_KEYS if os.getenv(k)), None)
        if not self.api_key:
            self.api_key = next(filter(None, map(setting, AZURE_KEYS)), None)
        if not self.api_key:
            raise ValueError("Azure API key required. Set AZURE_OPENAI_API_KEY or pass api_key.")
        self.client = openai.AzureOpenAI(
            api_key=self.api_key, azure_endpoint=endpoint,
            api_version=api_version or os.getenv("AZURE_OPENAI_API_VERSION") or "2024-10-21",
            **_network_bounds(),
        )

    def structured_complete(self, messages, output_schema, **kwargs):
        response = self._call_provider(lambda: self.client.beta.chat.completions.parse(
            model=self.model, messages=messages, response_format=output_schema,
            **_without_unsupported_temperature(self.model, kwargs)))
        self.last_structured_usage = _chat_usage(getattr(response, "usage", None), self.model)
        choice = response.choices[0]
        self._refuse_if_truncated(getattr(choice, "finish_reason", None), self.last_structured_usage)
        if getattr(choice.message, "refusal", None):
            raise ValueError(f"Model refused to respond: {choice.message.refusal}")
        if choice.message.parsed is None:
            raise ValueError("No structured output received from Azure")
        return choice.message.parsed


class BedrockLLM(LLM):
    """Amazon Bedrock Runtime Converse with AWS credentials or a client-local bearer token."""

    _ALIASES = {"deepseek": "deepseek.v3.2", "deepseek-v3": "deepseek.v3.2",
                "deepseek-r1": "us.deepseek.r1-v1:0"}

    def __init__(self, model: str, api_key=None, region=None, region_name=None):
        name = model.removeprefix("bedrock/")
        if not name.strip():
            raise ValueError("Bedrock requires a model ID after bedrock/")
        self.model = self._ALIASES.get(name.lower(), name)
        try:
            import boto3
            from botocore import UNSIGNED
            from botocore.config import Config
        except ImportError as error:
            raise ImportError("Bedrock requires boto3. Run pip install boto3 or pip install 'connectonion[bedrock]'") from error

        self.region = (region or region_name or os.getenv("BEDROCK_REGION") or os.getenv("AWS_REGION")
                       or os.getenv("AWS_DEFAULT_REGION") or boto3.Session().region_name or "us-east-1")
        self.api_key = api_key or os.getenv("AWS_BEARER_TOKEN_BEDROCK")
        config = Config(connect_timeout=LLM_CONNECT_TIMEOUT_SECONDS, read_timeout=LLM_READ_TIMEOUT_SECONDS,
                        retries={"max_attempts": LLM_MAX_RETRIES},
                        **({"signature_version": UNSIGNED} if self.api_key else {}))
        self.client = boto3.client("bedrock-runtime", region_name=self.region, config=config)
        if self.api_key:
            # Never mutate process-wide AWS credentials or sign a bearer request with SigV4.
            self.client.meta.events.register("before-send.bedrock-runtime.Converse", self._authorize)

    def _authorize(self, request, **kwargs):
        request.headers["Authorization"] = f"Bearer {self.api_key}"

    def complete(self, messages, tools=None, **kwargs) -> LLMResponse:
        from .bedrock import converse_messages, converse_options, converse_tool

        request = converse_messages(messages)
        if tools:
            request["toolConfig"] = {"tools": [converse_tool(tool) for tool in tools]}
            if "toolChoice" in kwargs:
                request["toolConfig"]["toolChoice"] = kwargs.pop("toolChoice")
        response = self._converse(modelId=self.model, **request, **converse_options(kwargs))
        blocks = response["output"]["message"]["content"]
        text = "".join(block["text"] for block in blocks if "text" in block) or None
        usage = self._usage(response.get("usage", {}))
        self._refuse_if_truncated(response.get("stopReason"), usage, text)
        calls = [ToolCall(use["name"], use["input"], use["toolUseId"])
                 for block in blocks if (use := block.get("toolUse"))]
        return LLMResponse(text, calls, response, usage)

    def _converse(self, **request):
        from botocore import exceptions as aws

        try:
            return self.client.converse(**request)
        except (aws.ConnectionError, aws.HTTPClientError) as error:
            raise LLMConnectionError(error, model=self.model, base_url=self.client.meta.endpoint_url) from error
        except (aws.NoCredentialsError, aws.PartialCredentialsError) as error:
            raise LLMAuthenticationError(error, model=self.model) from error
        except aws.ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status in (401, 403):
                raise LLMAuthenticationError(error, model=self.model) from error
            if status == 429:
                raise LLMRateLimitError(error, model=self.model) from error
            raise

    def _usage(self, data):
        inputs, outputs = data.get("inputTokens", 0), data.get("outputTokens", 0)
        read, written = data.get("cacheReadInputTokens", 0), data.get("cacheWriteInputTokens", 0)
        return TokenUsage(input_tokens=inputs, output_tokens=outputs, cached_tokens=read,
                          cache_write_tokens=written, total_tokens=data.get("totalTokens", 0),
                          cost=calculate_cost(self.model, inputs, outputs, read, written))

    def structured_complete(self, messages, output_schema, **kwargs):
        name = "return_structured_output"
        tool = {"name": name, "description": "Return the requested structured output.",
                "parameters": output_schema.model_json_schema()}
        response = self.complete(messages, tools=[tool], toolChoice={"tool": {"name": name}}, **kwargs)
        self.last_structured_usage = response.usage
        for call in response.tool_calls:
            if call.name == name:
                return output_schema.model_validate(call.arguments)
        raise ValueError("No structured output received from Bedrock")


class AnthropicLLM(LLM):
    """Anthropic Claude LLM implementation."""

    def __init__(self, api_key: Optional[str] = None, model: str = "claude-sonnet-4-20250514", max_tokens: int = 8192, **kwargs):
        import anthropic
        self.api_key = api_key or setting("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError("Anthropic API key required. Set ANTHROPIC_API_KEY environment variable or pass api_key parameter.")

        self.client = anthropic.Anthropic(api_key=self.api_key, **_network_bounds())
        self.model = model
        self.max_tokens = max_tokens  # Anthropic requires max_tokens (default 8192)

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation with optional tool support."""
        # Convert messages to Anthropic format
        anthropic_messages, system = self._convert_messages(messages)

        api_kwargs = {
            "model": self.model,
            "messages": anthropic_messages,
            "max_tokens": self.max_tokens,  # Required by Anthropic
            **kwargs  # User can override max_tokens via kwargs
        }

        if system:
            api_kwargs["system"] = system

        # Add tools if provided
        if tools:
            api_kwargs["tools"] = self._convert_tools(tools)

        response = self._call_provider(
            lambda: self.client.messages.create(**api_kwargs))
        usage = self._usage(response)

        # Parse tool calls if present
        tool_calls = []
        content = ""

        for block in response.content:
            if block.type == "text":
                content += block.text
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    name=block.name,
                    arguments=block.input,
                    id=block.id
                ))

        # A tool_use block cut at max_tokens arrives with whatever input the
        # SDK could salvage, so the check covers tool calls as well as text.
        self._refuse_if_truncated(getattr(response, "stop_reason", None), usage, content or None)

        return LLMResponse(
            content=content if content else None,
            tool_calls=tool_calls,
            raw_response=response,
            usage=usage,
        )

    def _usage(self, response) -> TokenUsage:
        """Anthropic uses input_tokens/output_tokens, plus cache read/write."""
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
        cached_tokens = getattr(response.usage, 'cache_read_input_tokens', 0) or 0
        cache_write_tokens = getattr(response.usage, 'cache_creation_input_tokens', 0) or 0
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            cache_write_tokens=cache_write_tokens,
            cost=calculate_cost(self.model, input_tokens, output_tokens,
                                cached_tokens, cache_write_tokens),
        )

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using tool calling method.

        Anthropic doesn't have native Pydantic support yet, so we use a tool calling
        workaround: create a dummy tool with the Pydantic schema and force its use.
        """
        # Convert messages to Anthropic format
        anthropic_messages, system = self._convert_messages(messages)

        # Create a tool with the Pydantic schema as input_schema
        tool = {
            "name": "return_structured_output",
            "description": "Returns the structured output based on the user's request",
            "input_schema": output_schema.model_json_schema()
        }

        # Set max_tokens with safe default
        api_kwargs = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": anthropic_messages,
            "tools": [tool],
            "tool_choice": {"type": "tool", "name": "return_structured_output"},
            **kwargs  # User can override max_tokens, temperature, etc.
        }

        if system:
            api_kwargs["system"] = system

        # Force the model to use this tool
        response = self._call_provider(
            lambda: self.client.messages.create(**api_kwargs))
        self.last_structured_usage = self._usage(response)
        self._refuse_if_truncated(getattr(response, "stop_reason", None), self.last_structured_usage)

        # Extract structured data from tool call
        for block in response.content:
            if block.type == "tool_use" and block.name == "return_structured_output":
                # Validate and return as Pydantic model
                return output_schema.model_validate(block.input)

        raise ValueError("No structured output received from Claude")

    def _convert_messages(self, messages: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], Optional[str]]:
        """Convert OpenAI-style messages to Anthropic format."""
        anthropic_messages = []
        system_parts = []
        i = 0

        while i < len(messages):
            msg = messages[i]

            # Anthropic accepts system instructions as a top-level request parameter.
            if msg["role"] == "system":
                if msg.get("content"):
                    system_parts.append(msg["content"])
                i += 1
                continue

            # Handle assistant messages with tool calls
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                content_blocks = []
                if msg.get("content"):
                    content_blocks.append({
                        "type": "text",
                        "text": msg["content"]
                    })

                for tc in msg["tool_calls"]:
                    content_blocks.append({
                        "type": "tool_use",
                        "id": tc["id"],
                        "name": tc["function"]["name"],
                        "input": json.loads(tc["function"]["arguments"]) if isinstance(tc["function"]["arguments"], str) else tc["function"]["arguments"]
                    })

                anthropic_messages.append({
                    "role": "assistant",
                    "content": content_blocks
                })

                # Now collect all the tool responses that follow immediately
                i += 1
                tool_results = []
                while i < len(messages) and messages[i]["role"] == "tool":
                    tool_msg = messages[i]
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_msg["tool_call_id"],
                        "content": tool_msg["content"]
                    })
                    i += 1

                # Add all tool results in a single user message
                if tool_results:
                    anthropic_messages.append({
                        "role": "user",
                        "content": tool_results
                    })

            # Handle tool role messages that aren't immediately after assistant tool calls
            elif msg["role"] == "tool":
                # This shouldn't happen in normal flow, but handle it just in case
                anthropic_messages.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": msg["tool_call_id"],
                        "content": msg["content"]
                    }]
                })
                i += 1

            # Handle user messages
            elif msg["role"] == "user":
                if isinstance(msg.get("content"), list):
                    # This is already a structured message
                    anthropic_msg = {
                        "role": "user",
                        "content": []
                    }
                    for item in msg["content"]:
                        if item.get("type") == "tool_result":
                            anthropic_msg["content"].append({
                                "type": "tool_result",
                                "tool_use_id": item["tool_call_id"],
                                "content": item["content"]
                            })
                        elif item.get("type") == "text":
                            anthropic_msg["content"].append({"type": "text", "text": item["text"]})
                        elif item.get("type") == "image_url":
                            anthropic_msg["content"].append(self._image_block(_image_url_of(item)))
                    anthropic_messages.append(anthropic_msg)
                else:
                    # Regular text message
                    anthropic_messages.append({
                        "role": "user",
                        "content": msg["content"]
                    })
                i += 1

            # Handle regular assistant messages
            elif msg["role"] == "assistant":
                anthropic_messages.append({
                    "role": "assistant",
                    "content": msg["content"]
                })
                i += 1

            else:
                i += 1

        system = "\n\n".join(system_parts)
        return anthropic_messages, system or None

    @staticmethod
    def _image_block(url: str) -> Dict[str, Any]:
        """An image_url part in Anthropic's shape: the bytes of a data URL, or a link it fetches."""
        if not url.startswith("data:"):
            return {"type": "image", "source": {"type": "url", "url": url}}
        head, data = url.split(",", 1)
        media_type = head.removeprefix("data:").split(";")[0].replace("image/jpg", "image/jpeg")
        return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}

    def _convert_tools(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert OpenAI-style tools to Anthropic format."""
        anthropic_tools = []

        for tool in tools:
            # Tools already in our internal format
            anthropic_tool = {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "input_schema": tool.get("parameters", {
                    "type": "object",
                    "properties": {},
                    "required": []
                })
            }
            anthropic_tools.append(anthropic_tool)

        return anthropic_tools


_GEMINI_38_SAMPLING_PARAMETERS = ("temperature", "top_p", "top_k", "candidate_count")
_GEMINI_38_REASONING_LEVELS = frozenset({"low", "medium", "high"})


def _normalize_gemini_chat_kwargs(model: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Keep Gemini 3.8 calls within Google's OpenAI-compatibility contract."""
    normalized = dict(kwargs)
    # This abstraction returns one complete LLMResponse. Keep an accidental
    # OpenAI stream flag from changing the SDK return type underneath it;
    # managed calls enforce the same complete-response boundary in oo-api.
    normalized.pop("stream", None)
    normalized.pop("stream_options", None)
    if model != "gemini-3.8-flash":
        return normalized

    ignored = [
        parameter
        for parameter in _GEMINI_38_SAMPLING_PARAMETERS
        if parameter in normalized
    ]
    for parameter in ignored:
        normalized.pop(parameter)
    if ignored:
        logger.warning(
            "Gemini 3.8 Flash ignores deprecated sampling parameters: %s",
            ", ".join(ignored),
        )

    if "thinking_budget" in normalized:
        raise ValueError(
            "gemini-3.8-flash does not accept thinking_budget; use "
            "reasoning_effort='low', 'medium', or 'high'"
        )
    effort = normalized.get("reasoning_effort")
    if effort is not None and effort not in _GEMINI_38_REASONING_LEVELS:
        raise ValueError(
            "gemini-3.8-flash reasoning_effort must be 'low', 'medium', or 'high'"
        )
    return normalized


def _is_openai_reasoning_model(model: str) -> bool:
    """OpenAI's reasoning models: the o-series and the gpt-5 family.

    `model` may carry a route prefix ("openai/o4-mini" on OpenRouter). The
    gpt-5 chat variants are ordinary chat models and keep their temperature.
    """
    name = model.removeprefix("openai/")
    if name.startswith(OPENAI_REASONING_PREFIXES):
        return True
    return name.startswith("gpt-5") and "chat" not in name


def _without_unsupported_temperature(model: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Drop a temperature an OpenAI reasoning model would refuse (#2701).

    These models accept only the default temperature and answer any other
    value with a 400. A side call (a plugin, a scorer) that pins one for a
    steady answer on other models should not fail the turn on these, and the
    caller asked for an answer, not for that number, so the model's default
    is used instead. Same idea as the Gemini 3.8 sampling parameters above.
    """
    if "temperature" not in kwargs or kwargs["temperature"] == 1:
        return kwargs
    if not _is_openai_reasoning_model(model):
        return kwargs
    kept = dict(kwargs)
    kept.pop("temperature")
    logger.debug("%s accepts only the default temperature; dropped temperature=%s",
                 model, kwargs["temperature"])
    return kept


class GeminiLLM(LLM):
    """Google Gemini LLM implementation using OpenAI-compatible endpoint."""

    # gemini-2.0-flash-exp was the default and Google has retired it: a bare
    # GeminiLLM(api_key=...) answered 404 for every call.
    def __init__(self, api_key: Optional[str] = None, model: str = DEFAULT_DIRECT_GEMINI_MODEL, **kwargs):
        import openai
        self.api_key = api_key or setting("GEMINI_API_KEY") or setting("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError("Gemini API key required. Set GEMINI_API_KEY environment variable or pass api_key parameter. (GOOGLE_API_KEY is also supported for backward compatibility)")

        # Use Gemini's OpenAI-compatible endpoint
        self.client = openai.OpenAI(
            api_key=self.api_key,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            **_network_bounds(),
        )
        self.model = model

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation using Gemini's OpenAI-compatible endpoint."""
        # Google's OpenAI-compatible layer refuses image models on
        # chat.completions. Observed in July 2026 on the branch this was ported
        # from: gemini-2.5-flash-image answered 400 "Image generation is not yet
        # supported on the chat.completions endpoint ... use
        # client.images.generate", and gemini-3-pro-image-preview answered 400
        # "Unhandled generated data mime type: image/jpeg". With tools there is
        # no images-API equivalent, so that case still goes to chat.completions
        # and gets Google's answer rather than a silently dropped tool list.
        if is_image_model(self.model) and not tools:
            return self._generate_images(messages, **kwargs)

        kwargs = _normalize_gemini_chat_kwargs(self.model, kwargs)
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **kwargs
        }

        if tools:
            api_kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
            api_kwargs["tool_choice"] = "auto"

        response = self._call_provider(
            lambda: self.client.chat.completions.create(**api_kwargs))
        message = response.choices[0].message

        # Extract token usage (OpenAI-compatible format)
        usage = None
        if hasattr(response, 'usage') and response.usage:
            input_tokens = response.usage.prompt_tokens
            output_tokens = response.usage.completion_tokens
            cached_tokens = 0
            if hasattr(response.usage, 'prompt_tokens_details') and response.usage.prompt_tokens_details:
                cached_tokens = getattr(response.usage.prompt_tokens_details, 'cached_tokens', 0) or 0
            cost = calculate_cost(self.model, input_tokens, output_tokens, cached_tokens)
            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
                cost=cost,
            )

        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        # Parse tool calls if present
        # Preserve extra_content for providers that need it (e.g., Gemini 3 thought_signature)
        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                extra = getattr(tc, 'extra_content', None)
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments,
                    id=tc.id,
                    extra_content=extra
                ))

        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            raw_response=response,
            usage=usage,
        )

    def _generate_images(self, messages: List[Dict[str, Any]], **kwargs) -> LLMResponse:
        """Generate images through the images API.

        images.generate takes one prompt, so only the last user message is
        sent; earlier turns are not. It reports no token usage either, so
        `usage` is None and the call adds nothing to an agent's total_cost:
        the charge is real, it is just not visible here.
        """
        result = self._call_provider(lambda: self.client.images.generate(
            model=self.model,
            prompt=_last_user_prompt(messages),
            response_format="b64_json",
            n=kwargs.get("n", 1),
        ))
        images = [_data_url(item.b64_json) for item in (result.data or [])
                  if getattr(item, "b64_json", None)]
        return LLMResponse(content=None, tool_calls=[], raw_response=result, images=images)

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using Gemini's OpenAI-compatible endpoint with beta.chat.completions.parse."""
        kwargs = _normalize_gemini_chat_kwargs(self.model, kwargs)
        completion = self._call_provider(lambda: self.client.beta.chat.completions.parse(
            model=self.model,
            messages=messages,
            response_format=output_schema,
            **kwargs
        ))
        self.last_structured_usage = _chat_usage(getattr(completion, "usage", None), self.model)
        return completion.choices[0].message.parsed


class GroqLLM(LLM):
    """Groq LLM implementation using OpenAI-compatible endpoint."""

    def __init__(self, api_key: Optional[str] = None, model: str = "groq/llama-3.3-70b-versatile", **kwargs):
        import openai
        self.api_key = api_key or setting("GROQ_API_KEY")
        if not self.api_key:
            raise ValueError("Groq API key required. Set GROQ_API_KEY environment variable or pass api_key parameter.")

        self.model = model.removeprefix("groq/")
        self.client = openai.OpenAI(
            api_key=self.api_key,
            base_url="https://api.groq.com/openai/v1",
            **_network_bounds(),
        )

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation using Groq's OpenAI-compatible endpoint."""
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **kwargs
        }

        if tools:
            api_kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
            api_kwargs["tool_choice"] = "auto"

        response = self._call_provider(
            lambda: self.client.chat.completions.create(**api_kwargs))

        message = response.choices[0].message

        usage = None
        if hasattr(response, 'usage') and response.usage:
            input_tokens = response.usage.prompt_tokens
            output_tokens = response.usage.completion_tokens
            cost = calculate_cost(self.model, input_tokens, output_tokens)
            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost=cost,
            )

        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments,
                    id=tc.id
                ))

        return LLMResponse(content=message.content, tool_calls=tool_calls, raw_response=response, usage=usage)

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using JSON-mode + schema validation.

        Uses chat.completions with JSON response format for compatibility with
        OpenAI-like providers that may not support beta parse endpoints.
        """
        schema_json = json.dumps(output_schema.model_json_schema(), indent=2)
        schema_instruction = (
            "Return ONLY valid JSON (no markdown) that matches this JSON Schema:\n"
            f"{schema_json}"
        )

        structured_messages = [{"role": "system", "content": schema_instruction}, *messages]

        completion = self._call_provider(lambda: self.client.chat.completions.create(
            model=self.model,
            messages=structured_messages,
            response_format={"type": "json_object"},
            **kwargs,
        ))
        self.last_structured_usage = _chat_usage(getattr(completion, "usage", None), self.model)
        content = completion.choices[0].message.content or "{}"
        return output_schema.model_validate_json(content)


class GrokLLM(LLM):
    """Grok (xAI) LLM implementation using OpenAI-compatible endpoint."""

    def __init__(self, api_key: Optional[str] = None, model: str = "grok/grok-4", **kwargs):
        import openai
        self.api_key = api_key or setting("XAI_API_KEY")
        if not self.api_key:
            raise ValueError("Grok API key required. Set XAI_API_KEY environment variable or pass api_key parameter.")

        self.model = model.removeprefix("grok/")
        self.client = openai.OpenAI(
            api_key=self.api_key,
            base_url="https://api.x.ai/v1",
            **_network_bounds(),
        )

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation using Grok's OpenAI-compatible endpoint."""
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **kwargs
        }

        if tools:
            api_kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
            api_kwargs["tool_choice"] = "auto"

        response = self._call_provider(
            lambda: self.client.chat.completions.create(**api_kwargs))
        message = response.choices[0].message

        usage = None
        if hasattr(response, 'usage') and response.usage:
            input_tokens = response.usage.prompt_tokens
            output_tokens = response.usage.completion_tokens
            cost = calculate_cost(self.model, input_tokens, output_tokens)
            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost=cost,
            )

        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments,
                    id=tc.id
                ))

        return LLMResponse(content=message.content, tool_calls=tool_calls, raw_response=response, usage=usage)

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using JSON-mode + schema validation."""
        schema_json = json.dumps(output_schema.model_json_schema(), indent=2)
        schema_instruction = (
            "Return ONLY valid JSON (no markdown) that matches this JSON Schema:\n"
            f"{schema_json}"
        )

        structured_messages = [{"role": "system", "content": schema_instruction}, *messages]

        completion = self._call_provider(lambda: self.client.chat.completions.create(
            model=self.model,
            messages=structured_messages,
            response_format={"type": "json_object"},
            **kwargs,
        ))
        self.last_structured_usage = _chat_usage(getattr(completion, "usage", None), self.model)
        content = completion.choices[0].message.content or "{}"
        return output_schema.model_validate_json(content)


class OpenRouterLLM(LLM):
    """OpenRouter LLM implementation using OpenAI-compatible endpoint."""

    def __init__(self, api_key: Optional[str] = None, model: str = "openrouter/openai/o4-mini", **kwargs):
        import openai
        self.api_key = api_key or setting("OPENROUTER_API_KEY")
        if not self.api_key:
            raise ValueError("OpenRouter API key required. Set OPENROUTER_API_KEY environment variable or pass api_key parameter.")

        self.model = model.removeprefix("openrouter/")

        # OpenRouter recommends these optional headers for request attribution.
        default_headers = {}
        if os.getenv("OPENROUTER_HTTP_REFERER"):
            default_headers["HTTP-Referer"] = os.getenv("OPENROUTER_HTTP_REFERER")
        if os.getenv("OPENROUTER_X_TITLE"):
            default_headers["X-Title"] = os.getenv("OPENROUTER_X_TITLE")

        client_kwargs = {
            "api_key": self.api_key,
            "base_url": "https://openrouter.ai/api/v1",
            **_network_bounds(),
        }
        if default_headers:
            client_kwargs["default_headers"] = default_headers

        self.client = openai.OpenAI(**client_kwargs)

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation using OpenRouter's OpenAI-compatible endpoint."""
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **_without_unsupported_temperature(self.model, kwargs)
        }

        # OpenRouter returns generated images only when the request asks for
        # the image modality; text models never get the parameter.
        if is_image_model(self.model):
            api_kwargs.setdefault("modalities", ["text", "image"])

        if tools:
            api_kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
            api_kwargs["tool_choice"] = "auto"

        response = self._call_provider(
            lambda: self.client.chat.completions.create(**api_kwargs))
        message = response.choices[0].message

        usage = None
        if hasattr(response, 'usage') and response.usage:
            input_tokens = response.usage.prompt_tokens
            output_tokens = response.usage.completion_tokens
            cost = calculate_cost(self.model, input_tokens, output_tokens)
            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost=cost,
            )

        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments,
                    id=tc.id
                ))

        return LLMResponse(
            content=_extract_text(message),
            tool_calls=tool_calls,
            raw_response=response,
            usage=usage,
            images=_extract_images(message),
        )

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using JSON-mode + schema validation.

        Uses chat.completions with JSON response format for compatibility with
        OpenAI-like providers that may not support beta parse endpoints.
        """
        schema_json = json.dumps(output_schema.model_json_schema(), indent=2)
        schema_instruction = (
            "Return ONLY valid JSON (no markdown) that matches this JSON Schema:\n"
            f"{schema_json}"
        )

        structured_messages = [{"role": "system", "content": schema_instruction}, *messages]

        completion = self._call_provider(lambda: self.client.chat.completions.create(
            model=self.model,
            messages=structured_messages,
            response_format={"type": "json_object"},
            **_without_unsupported_temperature(self.model, kwargs),
        ))
        self.last_structured_usage = _chat_usage(getattr(completion, "usage", None), self.model)
        content = completion.choices[0].message.content or "{}"
        return output_schema.model_validate_json(content)


class MistralLLM(LLM):
    """Mistral AI LLM implementation using OpenAI-compatible endpoint."""

    def __init__(self, api_key: Optional[str] = None, model: str = "mistral/mistral-large-latest", **kwargs):
        import openai
        self.api_key = api_key or setting("MISTRAL_API_KEY")
        if not self.api_key:
            raise ValueError("Mistral API key required. Set MISTRAL_API_KEY environment variable or pass api_key parameter.")

        self.model = model.removeprefix("mistral/")
        self.client = openai.OpenAI(
            api_key=self.api_key,
            base_url="https://api.mistral.ai/v1",
            **_network_bounds(),
        )

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation using Mistral's OpenAI-compatible endpoint."""
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **kwargs
        }

        if tools:
            api_kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
            api_kwargs["tool_choice"] = "auto"

        response = self._call_provider(
            lambda: self.client.chat.completions.create(**api_kwargs))
        message = response.choices[0].message

        usage = None
        if hasattr(response, 'usage') and response.usage:
            input_tokens = response.usage.prompt_tokens
            output_tokens = response.usage.completion_tokens
            cost = calculate_cost(self.model, input_tokens, output_tokens)
            usage = TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost=cost,
            )

        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments,
                    id=tc.id
                ))

        return LLMResponse(content=message.content, tool_calls=tool_calls, raw_response=response, usage=usage)

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using JSON-mode + schema validation.

        Uses chat.completions with JSON response format for compatibility with
        OpenAI-like providers that may not support beta parse endpoints.
        """
        schema_json = json.dumps(output_schema.model_json_schema(), indent=2)
        schema_instruction = (
            "Return ONLY valid JSON (no markdown) that matches this JSON Schema:\n"
            f"{schema_json}"
        )

        structured_messages = [{"role": "system", "content": schema_instruction}, *messages]

        completion = self._call_provider(lambda: self.client.chat.completions.create(
            model=self.model,
            messages=structured_messages,
            response_format={"type": "json_object"},
            **kwargs,
        ))
        self.last_structured_usage = _chat_usage(getattr(completion, "usage", None), self.model)
        content = completion.choices[0].message.content or "{}"
        return output_schema.model_validate_json(content)


# Model registry mapping model names to providers
MODEL_REGISTRY = {
    # OpenAI models
    "o3-mini": "openai",
    "o4-mini": "openai",

    # Claude 4 models
    "claude-opus-4.1": "anthropic",
    "claude-opus-4-1-20250805": "anthropic",
    "claude-opus-4-1": "anthropic",  # Alias
    "claude-opus-4": "anthropic",
    "claude-opus-4-20250514": "anthropic",
    "claude-opus-4-0": "anthropic",  # Alias
    "claude-sonnet-4": "anthropic",
    "claude-sonnet-4-20250514": "anthropic",
    "claude-sonnet-4-0": "anthropic",  # Alias
    "claude-3-7-sonnet-latest": "anthropic",
    "claude-3-7-sonnet-20250219": "anthropic",

    # Google Gemini models
    # Gemini 4, each verified answering on a real key with tool calls,
    # structured output and reasoning_effort (Argon 2026-10-15, Carbon and
    # Hydrogen 2026-11-13). None is the default; see DEFAULT_MODEL.
    "gemini-4-carbon": "google",
    "gemini-4-argon": "google",
    "gemini-4-hydrogen": "google",
    "gemini-3.8-flash": "google",
    "gemini-3.7-flash": "google",
    "gemini-3.6-flash": "google",
    "gemini-3.5-flash": "google",
    "gemini-3-pro-image-preview": "google",
    "gemini-2.5-pro": "google",
    "gemini-2.5-flash": "google",
    # gemini-3-pro-preview, gemini-2.0-flash-exp and gemini-2.0-flash-thinking-exp
    # used to be here. Google answers each with 404 "no longer available", and
    # -flash-exp was this module's own GeminiLLM default, so a bare
    # GeminiLLM(api_key=...) could not complete a call.
    #
    # Removing them does not stop anyone selecting them: create_llm falls
    # through to the prefix branch below and a `gemini-` name routes regardless.
    # This table is the curated list — what we vouch for and price — so what
    # dropping them buys is that we no longer recommend a dead name.
    #
    # Note that ListModels still advertises gemini-3-pro-preview and
    # gemini-2.0-flash. Being listed is not being callable, which is why
    # test_the_registry_offers_models_that_exist sends a real request per model
    # instead of comparing against that list.
}


def _response_mapping(value: Any) -> dict:
    """Read SDK-preserved extension objects without depending on one SDK type."""
    if isinstance(value, dict):
        return value
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump()
        return dumped if isinstance(dumped, dict) else {}
    if hasattr(value, "__dict__"):
        return {
            key: item
            for key, item in vars(value).items()
            if not key.startswith("_")
        }
    return {}


def _managed_token_usage(raw_usage: Any, model: str) -> TokenUsage:
    """Keep the managed server's measured usage and charge as one contract."""
    normalized = _response_mapping(getattr(raw_usage, "normalized", None))
    cost_details = _response_mapping(getattr(raw_usage, "cost_details", None))

    if normalized:
        input_tokens = int(normalized["input_tokens_total"])
        output_tokens = int(normalized["output_tokens"])
        cache_read = int(normalized.get("cache_read_input_tokens", 0))
        cache_write = int(normalized.get("cache_write_input_tokens", 0))
        cost = getattr(raw_usage, "cost_usd", None)
        if cost is None:
            cost = calculate_cost(
                model, input_tokens, output_tokens, cache_read, cache_write
            )
        provider_cost = normalized.get("provider_reported_cost_usd")
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cache_read,
            cache_write_tokens=cache_write,
            cost=float(cost),
            total_tokens=input_tokens + output_tokens,
            input_tokens_total=input_tokens,
            input_tokens_uncached=int(normalized["input_tokens_uncached"]),
            cache_read_input_tokens=cache_read,
            cache_write_input_tokens=cache_write,
            cache_write_5m_input_tokens=int(
                normalized.get("cache_write_5m_input_tokens", 0)
            ),
            cache_write_1h_input_tokens=int(
                normalized.get("cache_write_1h_input_tokens", 0)
            ),
            cache_metadata_status=normalized.get("cache_metadata_status"),
            provider=normalized.get("provider"),
            requested_model=normalized.get("requested_model"),
            provider_model=normalized.get("provider_model"),
            provider_reported_cost_usd=(
                float(provider_cost) if provider_cost is not None else None
            ),
            pricing_version=cost_details.get("pricing_version"),
            pricing_tier=cost_details.get("pricing_tier"),
            cost_details=cost_details or None,
        )

    # Compatibility with older oo-api deployments: preserve their OpenAI shape
    # and prefer the server's cost when present.
    input_tokens = raw_usage.prompt_tokens
    output_tokens = raw_usage.completion_tokens
    details = getattr(raw_usage, "prompt_tokens_details", None)
    cached_tokens = getattr(details, "cached_tokens", 0) or 0
    cost = getattr(raw_usage, "cost_usd", None)
    if cost is None:
        cost = calculate_cost(model, input_tokens, output_tokens, cached_tokens)
    server_total = getattr(raw_usage, "total_tokens", 0) or 0
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        cost=cost,
        total_tokens=(
            server_total if server_total > input_tokens + output_tokens else 0
        ),
    )


class OpenOnionLLM(LLM):
    """OpenOnion managed keys LLM implementation using OpenAI-compatible API."""

    def __init__(self, api_key: Optional[str] = None, model: str = DEFAULT_MODEL, **kwargs):
        # For co/ models, api_key is actually the auth token
        # Framework auto-loads .env, so OPENONION_API_KEY will be in environment
        import openai
        if api_key:
            # Explicit dependency injection is caller-owned. Only the implicit
            # environment fallback is checked against the local project.
            self.auth_token = api_key
        else:
            from ..credentials import require_ambient_api_key

            self.auth_token = require_ambient_api_key()

        # Strip co/ prefix - it's only for client-side routing
        self.model = model.removeprefix("co/")

        # All managed services share the same selected backend (#733).
        self.base_url = f"{backend_url()}/v1"

        # Use OpenAI client with OpenOnion endpoint.
        # SDK default connect timeout is 5s with 2 retries; one transient network
        # blip killed whole agent runs with APITimeoutError, so allow 20s connects
        # and more retries.
        self.client = openai.OpenAI(
            base_url=self.base_url,
            api_key=self.auth_token,
            **_network_bounds(max_retries=5),
        )

    def complete(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, **kwargs) -> LLMResponse:
        """Complete a conversation with optional tool support using OpenAI-compatible API."""
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            **_without_unsupported_temperature(self.model, kwargs)  # temperature, max_tokens, etc.
        }

        # Add tools if provided
        if tools:
            api_kwargs["tools"] = [{"type": "function", "function": tool} for tool in tools]
            api_kwargs["tool_choice"] = "auto"

        from uuid import uuid4

        response = self._call(lambda: self.client.chat.completions.create(**api_kwargs))

        message = response.choices[0].message

        usage = (
            _managed_token_usage(response.usage, self.model)
            if hasattr(response, 'usage') and response.usage
            else None
        )

        self._refuse_if_truncated(getattr(response.choices[0], "finish_reason", None), usage, message.content)

        # Parse tool calls if present
        # Preserve extra_content for providers that need it (e.g., Gemini 3 thought_signature)
        tool_calls = []
        if hasattr(message, 'tool_calls') and message.tool_calls:
            for tc in message.tool_calls:
                extra = getattr(tc, 'extra_content', None)
                tool_calls.append(ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments,
                    # Same fallback as OpenAICompatibleLLM: a missing id made
                    # every tool message share one id (#1322).
                    id=tc.id or f"call_{uuid4().hex}",
                    extra_content=extra
                ))

        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            raw_response=response,
            usage=usage,
        )

    def _call(self, send):
        """Make one request and translate the failures callers are written against.

        Shared by complete() and structured_complete(), because a depleted
        balance is a depleted balance whichever one you called. structured_complete()
        had no handling at all, so the documented InsufficientCreditsError — the
        one carrying balance, required, shortfall and address — surfaced as a raw
        openai.APIStatusError, and every `except InsufficientCreditsError` written
        against the documented behaviour missed it.

        One helper rather than a copied block: two copies of a translation table
        drift, and the half that drifts is the half nobody tested.
        """
        import openai
        if f"co/{self.model}" in RETIRED_MANAGED_MODELS:
            # Not sent at all: chat completions answers a retired model with 200
            # and a notice as the assistant's text, which an agent takes for the
            # model's own reply. Only the other endpoints answer 410.
            raise ModelRetiredError(None, model=f"co/{self.model}")
        try:
            return send()
        except openai.APIStatusError as e:
            if e.status_code == 402:
                raise InsufficientCreditsError(e) from e
            elif e.status_code == 503:
                raise ProviderServiceError(e) from e
            elif e.status_code == 403 and _is_paid_account_required(e):
                # Keyed on the backend's own error code, not on the status: a
                # 403 can mean other things, and guessing from the status alone
                # would tell a suspended account to go buy credits.
                raise PaidModelRequiredError(e) from e
            elif e.status_code == 410 and _is_model_retired(e):
                raise ModelRetiredError(e, model=f"co/{self.model}") from e
            elif e.status_code == 401:
                # Either the caller's OpenOnion key or oo-api's own upstream
                # credential was rejected; LLMAuthenticationError reads the body
                # to say which (#1728). Still use the shared provider-error
                # family so library and CLI callers can handle this without
                # depending on an OpenAI-compatible transport implementation.
                raise LLMAuthenticationError(e, model=f"co/{self.model}") from e
            logger.error(f"APIStatusError: status={e.status_code}, message={e.message}, body={getattr(e, 'body', None)}")
            raise
        except (openai.APITimeoutError, openai.APIConnectionError) as e:
            raise LLMConnectionError(e, model=f"co/{self.model}", base_url=self.base_url) from e
        except Exception as e:
            logger.error(f"LLM error: {type(e).__name__}: {e}")
            raise

    def structured_complete(self, messages: List[Dict], output_schema: Type[BaseModel], **kwargs) -> BaseModel:
        """Get structured Pydantic output using OpenAI-compatible chat completions API.

        Uses beta.chat.completions.parse() which routes through /v1/chat/completions,
        allowing proper provider routing for Gemini, OpenAI, and other models.
        """
        completion = self._call(lambda: self.client.beta.chat.completions.parse(
            model=self.model,
            messages=messages,
            response_format=output_schema,
            **_without_unsupported_temperature(self.model, kwargs)
        ))
        raw_usage = getattr(completion, "usage", None)
        self.last_structured_usage = (
            _managed_token_usage(raw_usage, self.model) if raw_usage else None)
        return completion.choices[0].message.parsed

    def get_balance(self) -> Optional[float]:
        """Fetch current account balance from OpenOnion API.

        Makes a GET request to /api/v1/auth/me endpoint to retrieve the user's
        current balance. This is called once at agent startup to display balance
        in the banner.

        Returns:
            Balance in USD (e.g., 4.22 for $4.22), or None if request fails

        Note:
            - Fast timeout (5s) to avoid hanging on network issues
            - Only called for co/ models (OpenOnion managed keys)
            - Returns None on any error (network, auth, etc.)
            - ~200ms typical latency, acceptable for startup
        """

        # Build auth endpoint URL (strip /v1 suffix)
        auth_url = f"{self.base_url.rstrip('/v1')}/api/v1/auth/me"

        # 15s timeout: balance ~200ms typical, but proxy/VPN users need more headroom
        # Network errors return None — balance is non-critical banner info
        try:
            response = requests.get(
                auth_url,
                headers={"Authorization": f"Bearer {self.auth_token}"},
                timeout=15
            )
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            return None

        if response.status_code == 200:
            data = response.json()
            return data.get("balance_usd")

        return None


# OpenAI's reasoning models, matched by explicit prefix.
#
# A bare startswith("o") sent every unprefixed model beginning with the letter o
# to OpenAI — "orca-2-13b" and "olmo" are real open-model names, and the caller
# got an OpenAI 404 for a model they never asked OpenAI about, with nothing
# pointing at the routing as the cause. Naming the families keeps a new one a
# one-line addition here, which is the only place it should need to be made.
OPENAI_REASONING_PREFIXES = ("o1", "o3", "o4")


def create_llm(model: str, api_key: Optional[str] = None, *, base_url: Optional[str] = None, **kwargs) -> LLM:
    """Factory function to create the appropriate LLM based on model name.
    
    Args:
        model: The model name (e.g., "o4-mini", "claude-sonnet-4-20250514", "gemini-3.8-flash")
        api_key: Optional API key to override environment variable
        base_url: Explicit Chat Completions API base for arbitrary model names.
            For azure/ this selects the Azure resource endpoint.
            Ollama also accepts OLLAMA_BASE_URL; custom endpoints never borrow
            cloud keys. Incompatible with the managed co/ prefix.
        **kwargs: Additional arguments to pass to the LLM constructor
    
    Returns:
        An LLM instance for the specified model
    
    Raises:
        ValueError: If the model is not recognized
    """
    # Explicit endpoints precede name inference: even a locally named gpt-* is
    # local when the caller supplies its server. Never borrow OPENAI_API_KEY.
    if model.startswith("azure/"):
        return AzureLLM(model=model, api_key=api_key, base_url=base_url, **kwargs)
    if model.startswith("bedrock/"):
        if base_url is not None:
            raise ValueError("bedrock/ uses AWS Runtime. Set region instead of base_url.")
        return BedrockLLM(model=model, api_key=api_key, **kwargs)
    if model.startswith("ollama/"):
        return OllamaLLM(model=model, api_key=api_key, base_url=base_url, **kwargs)
    if base_url is not None:
        if model.startswith("co/"):
            raise ValueError("Use a raw model name with base_url; co/ selects managed routing")
        return OpenAICompatibleLLM(model=model, api_key=api_key, base_url=base_url, **kwargs)

    # Check if it's a co/ model (OpenOnion managed keys)
    if model.startswith("co/"):
        return OpenOnionLLM(api_key=api_key, model=model, **kwargs)

    # Explicit provider prefixes for OpenAI-compatible third-party providers
    if model.startswith("groq/"):
        return GroqLLM(api_key=api_key, model=model, **kwargs)
    if model.startswith("openrouter/"):
        return OpenRouterLLM(api_key=api_key, model=model, **kwargs)
    if model.startswith("grok/"):
        return GrokLLM(api_key=api_key, model=model, **kwargs)
    if model.startswith("mistral/"):
        return MistralLLM(api_key=api_key, model=model, **kwargs)

    # Get provider from registry
    provider = MODEL_REGISTRY.get(model)

    if not provider:
        # Try to infer provider from model name
        if model.startswith("gpt") or model.startswith(OPENAI_REASONING_PREFIXES):
            provider = "openai"
        elif model.startswith("claude"):
            provider = "anthropic"
        elif model.startswith("gemini"):
            provider = "google"
        else:
            raise ValueError(f"Unknown model '{model}'")

    # Create the appropriate LLM
    if provider == "openai":
        return OpenAILLM(api_key=api_key, model=model, **kwargs)
    elif provider == "anthropic":
        return AnthropicLLM(api_key=api_key, model=model, **kwargs)
    elif provider == "google":
        return GeminiLLM(api_key=api_key, model=model, **kwargs)
    else:
        raise ValueError(f"Provider '{provider}' not implemented")
