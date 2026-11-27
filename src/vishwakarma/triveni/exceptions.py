"""Standardized, sanitized gateway errors for Triveni.

All errors sanitize provider-specific details. No raw exception strings,
API keys, authorization headers, or request contents are exposed.
Errors preserve enough information for agents and Brahma to classify
failures without exposing sensitive provider details.
"""

from typing import Protocol, runtime_checkable


class TriveniError(Exception):
    """Base error for all Triveni gateway failures."""


class UnknownProfileError(TriveniError):
    """Raised when a profile name is not found in the registry."""


class DisabledProfileError(TriveniError):
    """Raised when a profile is known but not enabled."""


class InvalidConfigurationError(TriveniError):
    """Raised when profile configuration is invalid (missing fields, bad values)."""


class MissingCredentialsError(TriveniError):
    """Raised when a required credential is not set in the environment."""


class ProviderError(TriveniError):
    """Base error for provider-side failures."""

    def __init__(self, message: str, provider: str | None = None):
        super().__init__(message)
        self.provider = provider


class ProviderAuthError(ProviderError):
    """Raised when the provider rejects credentials."""


class ProviderRateLimitError(ProviderError):
    """Raised when the provider rate-limits the request."""


class ProviderTimeoutError(ProviderError):
    """Raised when the provider request times out."""


class ProviderConnectionError(ProviderError):
    """Raised when the provider cannot be reached."""


class EmptyResponseError(ProviderError):
    """Raised when the provider returns an empty or malformed response."""


class TruncatedResponseError(ProviderError):
    """Raised when the response is truncated (finish_reason indicates length limit)."""

    def __init__(self, message: str, finish_reason: str | None = None, provider: str | None = None):
        super().__init__(message, provider)
        self.finish_reason = finish_reason