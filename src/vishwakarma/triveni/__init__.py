"""Triveni — Centralized LLM gateway for Vishwakarma.

Triveni is an infrastructure component (not an agent) that provides:
- Centralized LLM provider connectivity via LiteLLM SDK
- Reusable named LLM profiles
- Centralized credential resolution from environment variables
- Provider-independent gateway interface
- Per-request usage tracking and cost estimation
- Standardized, sanitized error handling

Triveni runs within the Vishwakarma Python process. No Docker container
or separate HTTP service is required.

Triveni is a deterministic infrastructure component. It has no system prompt,
no LLM of its own, no agent execution lifecycle, and no autonomous
decision-making capabilities.
"""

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
from .usage import UsageTracker, UsageRecord
from .gateway import EmbeddedTriveni

__all__ = [
    "LLMGateway",
    "LLMMessage",
    "LLMResponse",
    "LLMRequestContext",
    "TriveniError",
    "UnknownProfileError",
    "DisabledProfileError",
    "InvalidConfigurationError",
    "MissingCredentialsError",
    "ProviderError",
    "ProviderAuthError",
    "ProviderRateLimitError",
    "ProviderTimeoutError",
    "ProviderConnectionError",
    "EmptyResponseError",
    "TruncatedResponseError",
    "ProfileRegistry",
    "ProfileConfig",
    "CredentialResolver",
    "UsageTracker",
    "UsageRecord",
    "EmbeddedTriveni",
]