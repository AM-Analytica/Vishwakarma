"""Embedded Triveni — LLM gateway implementation.

Uses the LiteLLM Python SDK for provider abstraction. Runs within the
Vishwakarma Python process — no Docker container or separate HTTP service.

The gateway:
1. Resolves the requested profile from the registry.
2. Validates the profile is enabled.
3. Resolves the provider credential lazily.
4. Constructs the LiteLLM completion request.
5. Invokes litellm.completion() with num_retries=0.
6. Normalizes the response into LLMResponse.
7. Captures usage metadata (tokens, duration, cost).
8. Returns the normalized response.

No streaming, tool calling, async execution, automatic retries, or
automatic fallback is implemented in this milestone.
"""

import time
from typing import Any, Callable, Sequence

import litellm

from .interfaces import LLMGateway, LLMMessage, LLMResponse, LLMRequestContext
from .exceptions import (
    TriveniError,
    UnknownProfileError,
    DisabledProfileError,
    InvalidConfigurationError,
    MissingCredentialsError,
    ProviderError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderConnectionError,
    EmptyResponseError,
    TruncatedResponseError,
)
from .profiles import ProfileRegistry, ProfileConfig
from .credentials import CredentialResolver


class EmbeddedTriveni:
    """Embedded LLM gateway using the LiteLLM Python SDK.

    Runs within the Vishwakarma Python process. No Docker, no HTTP server,
    no background services, no provider credentials required at initialization.

    Initialization does NOT:
    - Make paid API calls
    - Require a running Docker daemon
    - Start an HTTP server
    - Start background services
    - Require configured provider credentials

    Usage:
        registry = ProfileRegistry()
        triveni = EmbeddedTriveni(profile_registry=registry)
        response = triveni.complete(
            profile="architect",
            messages=[LLMMessage(role="user", content="Design a calculator")],
        )

    For testing, inject a mock completion function:
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=mock_fn,
        )
    """

    def __init__(
        self,
        profile_registry: ProfileRegistry,
        credential_resolver: CredentialResolver | None = None,
        completion_fn: Callable[..., Any] | None = None,
    ):
        """Initialize the embedded Triveni gateway.

        Args:
            profile_registry: Registry of LLM profiles.
            credential_resolver: Credential resolver (default: CredentialResolver()).
            completion_fn: Optional override for litellm.completion (for testing).
                When None, uses litellm.completion.
        """
        self._registry = profile_registry
        self._cred_resolver = credential_resolver or CredentialResolver()
        self._completion_fn = completion_fn or litellm.completion

    def complete(
        self,
        profile: str,
        messages: Sequence[LLMMessage],
        context: LLMRequestContext | None = None,
    ) -> LLMResponse:
        """Complete a chat request using the specified LLM profile.

        Args:
            profile: The profile name to use.
            messages: A sequence of LLMMessage objects.
            context: Optional request context for tracking.

        Returns:
            An LLMResponse with generated text and usage metadata.

        Raises:
            UnknownProfileError: Profile name not registered.
            DisabledProfileError: Profile registered but not enabled.
            MissingCredentialsError: Required credential not set.
            ProviderError: Provider returned an error.
        """
        # 1. Resolve profile
        config = self._registry.get(profile)

        # 2. Resolve credentials (lazy — only when profile is invoked)
        api_key = self._cred_resolver.resolve(config.credential_ref)

        # 3. Build LiteLLM request params
        litellm_messages = [
            {"role": msg.role, "content": msg.content}
            for msg in messages
        ]
        request_params: dict[str, Any] = {
            "model": config.model,
            "messages": litellm_messages,
            "api_key": api_key,
            "num_retries": 0,
        }
        if config.max_tokens is not None:
            request_params["max_tokens"] = config.max_tokens
        if config.timeout is not None:
            request_params["timeout"] = config.timeout
        if config.temperature is not None:
            request_params["temperature"] = config.temperature

        # 4. Invoke provider
        start_time = time.monotonic()
        try:
            raw_response = self._completion_fn(**request_params)
        except litellm.AuthenticationError:
            raise ProviderAuthError("Provider authentication failed") from None
        except litellm.RateLimitError:
            raise ProviderRateLimitError("Provider rate limit exceeded") from None
        except litellm.Timeout:
            raise ProviderTimeoutError("Provider request timed out") from None
        except litellm.APIConnectionError:
            raise ProviderConnectionError("Provider connection failed") from None
        except litellm.APIError as e:
            # Sanitize — don't expose raw exception string
            raise ProviderError(f"Provider API error: {type(e).__name__}") from None
        except Exception:
            raise ProviderError("Unexpected provider error") from None
        finally:
            # Duration is captured even on error (but only used on success)
            pass

        elapsed = time.monotonic() - start_time

        # 5. Extract response
        if not raw_response.choices:
            raise EmptyResponseError("Provider returned no choices")
        choice = raw_response.choices[0]
        content = choice.message.content
        if not content:
            raise EmptyResponseError("Provider returned empty content")

        finish_reason = getattr(choice, "finish_reason", None)

        # 6. Handle truncation
        if finish_reason == "length":
            raise TruncatedResponseError(
                "Response was truncated due to max_tokens limit",
                finish_reason=finish_reason,
            )

        # 7. Extract usage
        input_tokens: int | None = None
        output_tokens: int | None = None
        total_tokens: int | None = None
        if hasattr(raw_response, "usage") and raw_response.usage:
            input_tokens = getattr(raw_response.usage, "prompt_tokens", None)
            output_tokens = getattr(raw_response.usage, "completion_tokens", None)
            total_tokens = getattr(raw_response.usage, "total_tokens", None)

        # 8. Extract cost
        estimated_cost: float | None = None
        actual_cost: float | None = None
        hidden_params = getattr(raw_response, "_hidden_params", None) or {}
        if isinstance(hidden_params, dict):
            cost_val = hidden_params.get("response_cost")
            if cost_val is not None and cost_val > 0:
                estimated_cost = float(cost_val)
                actual_cost = float(cost_val)  # LiteLLM estimates from model pricing

        # 9. Extract provider and model info
        model = getattr(raw_response, "model", config.model)
        provider: str | None = None
        if "/" in config.model:
            provider = config.model.split("/")[0]

        # 10. Extract request ID
        request_id = getattr(raw_response, "id", None)

        # 11. Build response
        return LLMResponse(
            content=content,
            profile=profile,
            model=model,
            provider=provider,
            finish_reason=finish_reason,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            request_duration_seconds=elapsed,
            estimated_cost=estimated_cost,
            actual_cost=actual_cost,
            request_id=request_id,
        )