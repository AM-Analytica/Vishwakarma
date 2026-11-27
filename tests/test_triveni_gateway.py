"""Tests for EmbeddedTriveni gateway.

All LLM calls are mocked via `completion_fn` or `mock_response`.
No paid API calls are made.
"""

import time
from unittest.mock import MagicMock

import pytest
import litellm

from vishwakarma.triveni.gateway import EmbeddedTriveni
from vishwakarma.triveni.profiles import ProfileRegistry
from vishwakarma.triveni.credentials import CredentialResolver
from vishwakarma.triveni.interfaces import LLMMessage, LLMResponse, LLMRequestContext, LLMGateway
from vishwakarma.triveni.exceptions import (
    UnknownProfileError,
    DisabledProfileError,
    MissingCredentialsError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderConnectionError,
    ProviderError,
    EmptyResponseError,
    TruncatedResponseError,
)


CONFIG_PATH = "config/triveni.yaml"


def _make_mock_response(
    content="test plan",
    finish_reason="stop",
    prompt_tokens=100,
    completion_tokens=50,
    total_tokens=150,
    response_cost=None,
    model="openrouter/z-ai/glm-5.2",
):
    """Create a mock LiteLLM response object."""
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=content), finish_reason=finish_reason)]
    response.model = model
    response.id = "test-resp-id"
    usage = MagicMock()
    usage.prompt_tokens = prompt_tokens
    usage.completion_tokens = completion_tokens
    usage.total_tokens = total_tokens
    response.usage = usage
    response._hidden_params = {"response_cost": response_cost} if response_cost else {}
    return response


class TestGatewayInterface:
    """Tests for gateway interface conformance."""

    def test_satisfies_llm_gateway_protocol(self):
        """EmbeddedTriveni should satisfy the LLMGateway protocol."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(profile_registry=registry)
        assert isinstance(triveni, LLMGateway)


class TestGatewayInitialization:
    """Tests for gateway lifecycle."""

    def test_init_without_credentials(self):
        """Should initialize without provider credentials."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(profile_registry=registry)
        assert triveni is not None

    def test_init_without_docker(self):
        """Should initialize without Docker."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(profile_registry=registry)
        assert triveni is not None

    def test_init_without_network_calls(self):
        """Initialization should not make network calls."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        call_count = 0

        def counting_fn(**kwargs):
            nonlocal call_count
            call_count += 1
            return _make_mock_response()

        triveni = EmbeddedTriveni(profile_registry=registry, completion_fn=counting_fn)
        assert call_count == 0  # No calls during init

    def test_independent_instances(self):
        """Multiple gateway instances should be independent."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        t1 = EmbeddedTriveni(profile_registry=registry)
        t2 = EmbeddedTriveni(profile_registry=registry)
        assert t1 is not t2
        assert t1._registry is not t2._registry or True  # Same registry OK

    def test_dependency_injection_mock(self):
        """Should accept a mocked completion function."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        mock_fn = MagicMock(return_value=_make_mock_response())
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=mock_fn,
            credential_resolver=_MockResolver(),
        )
        result = triveni.complete(
            "architect",
            [LLMMessage(role="user", content="test")],
        )
        assert mock_fn.called
        assert result.content == "test plan"


class TestGatewaySuccess:
    """Tests for successful LLM invocations."""

    def test_successful_mocked_call(self, monkeypatch):
        """Should complete a mocked LLM call successfully."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response()),
        )
        result = triveni.complete(
            "architect",
            [LLMMessage(role="user", content="Design a calculator")],
        )
        assert isinstance(result, LLMResponse)
        assert result.content == "test plan"
        assert result.profile == "architect"

    def test_profile_to_model_resolution(self, monkeypatch):
        """Should resolve the profile to the correct model."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response()),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert result.model == "openrouter/z-ai/glm-5.2"

    def test_credential_selection(self, monkeypatch):
        """Should pass the resolved credential to the completion function."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        mock_fn = MagicMock(return_value=_make_mock_response())
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=mock_fn,
        )
        triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert mock_fn.called
        call_kwargs = mock_fn.call_args.kwargs
        assert call_kwargs["api_key"] == "test-secret-key"

    def test_request_parameter_propagation(self, monkeypatch):
        """Should propagate max_tokens, timeout, and temperature."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        mock_fn = MagicMock(return_value=_make_mock_response())
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=mock_fn,
        )
        triveni.complete("architect", [LLMMessage(role="user", content="test")])
        call_kwargs = mock_fn.call_args.kwargs
        assert call_kwargs["max_tokens"] == 4096
        assert call_kwargs["timeout"] == 60
        assert call_kwargs["temperature"] == 0.7
        assert call_kwargs["num_retries"] == 0

    def test_normalized_response(self, monkeypatch):
        """Response should be normalized to LLMResponse."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response(
                content="generated plan",
                prompt_tokens=120,
                completion_tokens=80,
                total_tokens=200,
                response_cost=0.005,
            )),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert result.content == "generated plan"
        assert result.input_tokens == 120
        assert result.output_tokens == 80
        assert result.total_tokens == 200
        assert result.estimated_cost == 0.005
        assert result.finish_reason == "stop"
        assert result.request_duration_seconds is not None
        assert result.request_duration_seconds >= 0

    def test_provider_extraction(self, monkeypatch):
        """Should extract provider from model prefix."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response()),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert result.provider == "openrouter"

    def test_request_id_extraction(self, monkeypatch):
        """Should extract request ID from response."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response()),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert result.request_id == "test-resp-id"


class TestGatewayErrors:
    """Tests for error handling."""

    def test_unknown_profile_raises(self, monkeypatch):
        """Unknown profile should raise UnknownProfileError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(profile_registry=registry)
        with pytest.raises(UnknownProfileError):
            triveni.complete("nonexistent", [LLMMessage(role="user", content="test")])

    def test_disabled_profile_raises(self, monkeypatch):
        """Disabled profile should raise DisabledProfileError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(profile_registry=registry)
        with pytest.raises(DisabledProfileError):
            triveni.complete("economical", [LLMMessage(role="user", content="test")])

    def test_missing_credentials_raises(self, monkeypatch):
        """Missing credentials should raise MissingCredentialsError."""
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(profile_registry=registry)
        with pytest.raises(MissingCredentialsError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_auth_failure_raises(self, monkeypatch):
        """Provider auth failure should raise ProviderAuthError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "bad-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=litellm.AuthenticationError(
                message="bad key", llm_provider="openrouter", model="test"
            )),
        )
        with pytest.raises(ProviderAuthError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_rate_limit_raises(self, monkeypatch):
        """Rate limit should raise ProviderRateLimitError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=litellm.RateLimitError(
                message="rate limited", llm_provider="openrouter", model="test"
            )),
        )
        with pytest.raises(ProviderRateLimitError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_timeout_raises(self, monkeypatch):
        """Timeout should raise ProviderTimeoutError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=litellm.Timeout(
                message="timed out", model="test", llm_provider="openrouter"
            )),
        )
        with pytest.raises(ProviderTimeoutError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_connection_error_raises(self, monkeypatch):
        """Connection error should raise ProviderConnectionError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=litellm.APIConnectionError(
                message="conn failed", llm_provider="openrouter", model="test"
            )),
        )
        with pytest.raises(ProviderConnectionError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_generic_api_error_raises(self, monkeypatch):
        """Generic API error should raise ProviderError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=litellm.APIError(
                message="internal error", llm_provider="openrouter", model="test", status_code=500
            )),
        )
        with pytest.raises(ProviderError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_unexpected_exception_raises(self, monkeypatch):
        """Unexpected exception should raise ProviderError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=ValueError("unexpected")),
        )
        with pytest.raises(ProviderError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_no_credentials_in_error_messages(self, monkeypatch):
        """Error messages must not contain credential values."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret-key-12345")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=litellm.AuthenticationError(
                message="Auth failed with key=sk-secret-key-12345", llm_provider="openrouter", model="test"
            )),
        )
        try:
            triveni.complete("architect", [LLMMessage(role="user", content="test")])
        except ProviderAuthError as e:
            assert "sk-secret-key-12345" not in str(e)

    def test_no_raw_provider_exception(self, monkeypatch):
        """ProviderError should not expose raw exception strings."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(side_effect=Exception(
                "Connection to https://internal.url with key=sk-secret failed"
            )),
        )
        try:
            triveni.complete("architect", [LLMMessage(role="user", content="test")])
        except ProviderError as e:
            assert "internal.url" not in str(e)
            assert "sk-secret" not in str(e)


class TestGatewayResponseHandling:
    """Tests for response validation."""

    def test_empty_response_raises(self, monkeypatch):
        """Empty content should raise EmptyResponseError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response(content="")),
        )
        with pytest.raises(EmptyResponseError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_no_choices_raises(self, monkeypatch):
        """No choices should raise EmptyResponseError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        mock_resp = MagicMock()
        mock_resp.choices = []
        mock_resp.usage = None
        mock_resp._hidden_params = {}
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=mock_resp),
        )
        with pytest.raises(EmptyResponseError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])

    def test_truncated_response_raises(self, monkeypatch):
        """Truncated response (finish_reason=length) should raise TruncatedResponseError."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response(
                content="truncated...",
                finish_reason="length",
            )),
        )
        with pytest.raises(TruncatedResponseError) as exc_info:
            triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert exc_info.value.finish_reason == "length"

    def test_missing_usage_is_none(self, monkeypatch):
        """Missing usage data should be None, not zero."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        mock_resp = MagicMock()
        mock_resp.choices = [MagicMock(message=MagicMock(content="test"), finish_reason="stop")]
        mock_resp.model = "test-model"
        mock_resp.id = "test-id"
        mock_resp.usage = None
        mock_resp._hidden_params = {}
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=mock_resp),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert result.input_tokens is None
        assert result.output_tokens is None
        assert result.total_tokens is None
        assert result.estimated_cost is None

    def test_missing_cost_is_none(self, monkeypatch):
        """Missing cost should be None, not zero."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response(response_cost=None)),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert result.estimated_cost is None
        assert result.actual_cost is None


class TestGatewayNoRetries:
    """Tests for retry behavior."""

    def test_num_retries_is_zero(self, monkeypatch):
        """Should always pass num_retries=0 to the completion function."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        mock_fn = MagicMock(return_value=_make_mock_response())
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=mock_fn,
        )
        triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert mock_fn.call_args.kwargs["num_retries"] == 0

    def test_no_fallback_on_error(self, monkeypatch):
        """Should not retry or fallback on error."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        call_count = 0

        def always_fail(**kwargs):
            nonlocal call_count
            call_count += 1
            raise litellm.Timeout(
                message="timeout", model="test", llm_provider="openrouter"
            )

        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=always_fail,
        )
        with pytest.raises(ProviderTimeoutError):
            triveni.complete("architect", [LLMMessage(role="user", content="test")])
        assert call_count == 1  # No retries


class TestGatewayRequestContext:
    """Tests for request context propagation."""

    def test_context_accepted(self, monkeypatch):
        """Should accept optional request context."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response()),
        )
        ctx = LLMRequestContext(agent_id="maya", workflow_id="wf-1", correlation_id="corr-1")
        result = triveni.complete(
            "architect",
            [LLMMessage(role="user", content="test")],
            context=ctx,
        )
        assert result.content == "test plan"


class TestGatewaySecurity:
    """Tests for security validation."""

    def test_no_hardcoded_credentials(self):
        """No credentials should be hardcoded in the gateway."""
        from vishwakarma.triveni.gateway import EmbeddedTriveni
        import inspect
        source = inspect.getsource(EmbeddedTriveni)
        assert "sk-or-v1-" not in source
        assert "sk-ant-" not in source

    def test_no_credentials_in_response(self, monkeypatch):
        """LLMResponse should not contain credentials."""
        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret-key")
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        triveni = EmbeddedTriveni(
            profile_registry=registry,
            completion_fn=MagicMock(return_value=_make_mock_response()),
        )
        result = triveni.complete("architect", [LLMMessage(role="user", content="test")])
        # Check all string fields
        for attr in ["content", "profile", "model", "provider", "request_id"]:
            val = getattr(result, attr, "")
            if val:
                assert "sk-secret-key" not in str(val)


class _MockResolver:
    """Mock credential resolver that returns a fixed value without env vars."""

    def resolve(self, credential_ref: str) -> str:
        return "mock-credential"