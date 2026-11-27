"""Usage tracking for Triveni.

Tracks per-request usage metadata: token counts, request duration,
estimated cost, and provider-reported cost. Usage metadata belongs to
the individual request and does not leak between executions.

No persistent usage storage or database is implemented.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class UsageRecord:
    """Usage record for a single LLM request.

    All cost values use `float | None` — None means "unavailable",
    not zero. Callers should check for None rather than falsy values.

    Attributes:
        profile: The profile name used for the request.
        model: The resolved model identifier.
        provider: The provider name, where available.
        status: Request status ("success" or "error").
        input_tokens: Number of input tokens, or None if unavailable.
        output_tokens: Number of output tokens, or None if unavailable.
        total_tokens: Total tokens, or None if unavailable.
        request_duration_seconds: Wall-clock duration of the request.
        estimated_cost: Estimated cost in USD, or None if unavailable.
        actual_cost: Provider-reported cost in USD, or None if not available.
        agent_id: Agent identifier from request context, or None.
        workflow_id: Workflow identifier from request context, or None.
        correlation_id: Correlation identifier, or None.
    """

    profile: str
    model: str
    provider: str | None = None
    status: str = "success"
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    request_duration_seconds: float | None = None
    estimated_cost: float | None = None
    actual_cost: float | None = None
    agent_id: str | None = None
    workflow_id: str | None = None
    correlation_id: str | None = None


class UsageTracker:
    """Tracks per-request usage for Triveni.

    Usage metadata is captured per-request and returned with the response.
    No shared mutable state — each `complete` call produces its own
    UsageRecord embedded in the LLMResponse.

    No persistent usage storage or database is implemented.
    """