"""Provider-independent gateway interface and response contracts.

Defines the public interface that agents consume. The interface is a
Python Protocol — any object with a compatible `complete` method
satisfies it. No inheritance required.

A future remote gateway adapter can implement this interface without
requiring changes to Maya, Hanuman, or other agents.
"""

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable, Sequence


@dataclass(frozen=True)
class LLMMessage:
    """A single message in a chat completion request.

    Attributes:
        role: Message role — "system", "user", or "assistant".
        content: Message content string.
    """

    role: str
    content: str


@dataclass(frozen=True)
class LLMRequestContext:
    """Optional context for a gateway request.

    Attributes:
        agent_id: Identifier of the requesting agent (e.g., "maya").
        workflow_id: Identifier of the workflow run.
        correlation_id: Identifier for correlating requests across components.
    """

    agent_id: str | None = None
    workflow_id: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class LLMResponse:
    """Provider-independent response from an LLM gateway completion.

    All usage and cost values use `float | None` — None means "unavailable",
    not zero. Callers should check for None rather than falsy values.

    Attributes:
        content: The generated text. Empty string on error or empty response.
        profile: The profile name that was requested.
        model: The resolved model identifier (provider-specific).
        provider: The provider name, where available.
        finish_reason: Why generation stopped ("stop", "length", "tool_calls", etc.).
        input_tokens: Number of input (prompt) tokens, or None if unavailable.
        output_tokens: Number of output (completion) tokens, or None if unavailable.
        total_tokens: Total tokens, or None if unavailable.
        request_duration_seconds: Wall-clock duration of the request.
        estimated_cost: Estimated cost in USD, or None if unavailable.
        actual_cost: Provider-reported cost in USD, or None if not available.
        request_id: Provider request identifier, where available.
    """

    content: str
    profile: str
    model: str
    provider: str | None = None
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    request_duration_seconds: float | None = None
    estimated_cost: float | None = None
    actual_cost: float | None = None
    request_id: str | None = None


@runtime_checkable
class LLMGateway(Protocol):
    """Provider-independent LLM gateway interface.

    Any object with a compatible `complete` method satisfies this protocol.
    No inheritance required — structural subtyping (duck typing).

    This interface allows a future remote gateway implementation without
    requiring changes to agent source code.
    """

    def complete(
        self,
        profile: str,
        messages: Sequence[LLMMessage],
        context: LLMRequestContext | None = None,
    ) -> LLMResponse:
        """Complete a chat request using the specified LLM profile.

        Args:
            profile: The profile name to use for this request.
            messages: A sequence of LLMMessage objects.
            context: Optional request context for tracking.

        Returns:
            An LLMResponse with the generated text and usage metadata.

        Raises:
            UnknownProfileError: If the profile name is not registered.
            DisabledProfileError: If the profile is registered but disabled.
            MissingCredentialsError: If the required credential is not set.
            ProviderError: If the provider returns an error.
        """
        ...