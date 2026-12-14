"""Tests for TriveniMayaAgent — Triveni-powered design agent.

All tests use a fake LLMGateway (FakeGateway) that implements the
complete() protocol method. No real API calls are made except in the
opt-in integration test.

Tests cover:
- Successful architecture generation
- Empty and malformed responses
- Missing credentials
- Missing/disabled model profiles
- Gateway failures (provider errors)
- Timeout behavior
- Usage attribution
- Credential leakage prevention
- Context propagation (LLMRequestContext)
- AgentBackend protocol compliance
- System prompt loading (default + custom)
- CLI --maya triveni integration
- Backward compatibility (existing tests still pass)
- Opt-in live OpenRouter integration through Triveni
"""

import os
import pytest

from vishwakarma.agents.base import AgentBackend, AgentResult
from vishwakarma.agents.triveni_maya import TriveniMayaAgent
from vishwakarma.triveni.interfaces import (
    LLMGateway,
    LLMMessage,
    LLMResponse,
    LLMRequestContext,
)
from vishwakarma.triveni.exceptions import (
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


# --- Fake Gateway for testing ---


class FakeGateway:
    """Fake LLMGateway for testing TriveniMayaAgent.

    Returns a configurable response or raises a configurable exception.
    Records the arguments it was called with for assertion.
    """

    def __init__(
        self,
        response: LLMResponse | None = None,
        exception: Exception | None = None,
    ):
        self._response = response
        self._exception = exception
        self.call_count = 0
        self.last_profile: str | None = None
        self.last_messages: list[LLMMessage] | None = None
        self.last_context: LLMRequestContext | None = None

    def complete(
        self,
        profile: str,
        messages: list[LLMMessage],
        context: LLMRequestContext | None = None,
    ) -> LLMResponse:
        self.call_count += 1
        self.last_profile = profile
        self.last_messages = list(messages)
        self.last_context = context

        if self._exception is not None:
            raise self._exception
        if self._response is None:
            raise RuntimeError("FakeGateway not configured with a response")
        return self._response


def make_response(
    content: str = "## Implementation Plan\n\n1. Component A\n2. Component B",
    profile: str = "architect",
    model: str = "openrouter/z-ai/glm-5.2",
    input_tokens: int = 150,
    output_tokens: int = 300,
    total_tokens: int = 450,
    estimated_cost: float = 0.001,
) -> LLMResponse:
    """Build a realistic LLMResponse for tests."""
    return LLMResponse(
        content=content,
        profile=profile,
        model=model,
        provider="openrouter",
        finish_reason="stop",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        request_duration_seconds=1.23,
        estimated_cost=estimated_cost,
        actual_cost=estimated_cost,
        request_id="req-test-123",
    )


# --- Tests ---


class TestTriveniMayaAgentSuccess:
    """Tests for successful architecture generation."""

    def test_triveni_maya_success(self):
        """Successful architecture generation returns AgentResult with the plan."""
        gateway = FakeGateway(response=make_response(content="## Plan\n1. Do X\n2. Do Y"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is True
        assert "## Plan" in result.output
        assert result.error is None
        assert gateway.call_count == 1

    def test_triveni_maya_profile_used(self):
        """The agent requests the 'architect' profile by default."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {})

        assert gateway.last_profile == "architect"

    def test_triveni_maya_custom_profile(self):
        """A custom profile name is passed through to the gateway."""
        gateway = FakeGateway(response=make_response(profile="coding"))
        agent = TriveniMayaAgent(gateway=gateway, profile="coding")
        agent.run("Build a calculator", {})

        assert gateway.last_profile == "coding"


class TestTriveniMayaAgentEmptyAndMalformed:
    """Tests for empty and malformed responses."""

    def test_triveni_maya_empty_response(self):
        """Empty content from gateway returns failure."""
        gateway = FakeGateway(response=make_response(content=""))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert result.output == ""
        assert "empty" in result.error.lower()

    def test_triveni_maya_malformed_response_none_content(self):
        """None content in response is treated as empty."""
        gateway = FakeGateway(response=LLMResponse(
            content=None,  # type: ignore — testing malformed
            profile="architect",
            model="test-model",
        ))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert result.output == ""
        assert "empty" in result.error.lower()


class TestTriveniMayaAgentMissingCredentials:
    """Tests for missing credentials."""

    def test_triveni_maya_missing_credentials(self):
        """MissingCredentialsError is caught and sanitized."""
        gateway = FakeGateway(exception=MissingCredentialsError())
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "credentials" in result.error.lower()
        assert "OPENROUTER" not in result.error
        assert "sk-" not in result.error


class TestTriveniMayaAgentProfileErrors:
    """Tests for missing and disabled profiles."""

    def test_triveni_maya_unknown_profile(self):
        """UnknownProfileError is caught and includes profile name (not a secret)."""
        gateway = FakeGateway(exception=UnknownProfileError("architect"))
        agent = TriveniMayaAgent(gateway=gateway, profile="architect")
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "architect" in result.error  # Profile name is a config identifier
        assert "not found" in result.error.lower()

    def test_triveni_maya_disabled_profile(self):
        """DisabledProfileError is caught and includes profile name."""
        gateway = FakeGateway(exception=DisabledProfileError("architect"))
        agent = TriveniMayaAgent(gateway=gateway, profile="architect")
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "architect" in result.error
        assert "disabled" in result.error.lower()

    def test_triveni_maya_invalid_configuration(self):
        """InvalidConfigurationError is caught and sanitized."""
        gateway = FakeGateway(exception=InvalidConfigurationError("bad model"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "invalid" in result.error.lower()
        assert "bad model" not in result.error  # No raw exception details


class TestTriveniMayaAgentProviderErrors:
    """Tests for gateway/provider failures."""

    def test_triveni_maya_provider_error(self):
        """Generic ProviderError is caught and sanitized."""
        gateway = FakeGateway(exception=ProviderError("raw provider detail with sk-key"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "provider error" in result.error.lower()
        assert "sk-key" not in result.error
        assert "raw provider detail" not in result.error

    def test_triveni_maya_provider_auth_error(self):
        """ProviderAuthError is caught and sanitized."""
        gateway = FakeGateway(exception=ProviderAuthError("key=sk-sec...2345"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "authentication" in result.error.lower()
        assert "sk-" not in result.error

    def test_triveni_maya_provider_rate_limit(self):
        """ProviderRateLimitError is caught and sanitized."""
        gateway = FakeGateway(exception=ProviderRateLimitError("rate limited"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "rate limit" in result.error.lower()

    def test_triveni_maya_provider_timeout(self):
        """ProviderTimeoutError is caught and sanitized."""
        gateway = FakeGateway(exception=ProviderTimeoutError("timed out"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "timed out" in result.error.lower()

    def test_triveni_maya_provider_connection(self):
        """ProviderConnectionError is caught and sanitized."""
        gateway = FakeGateway(exception=ProviderConnectionError("conn failed"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "connection" in result.error.lower()

    def test_triveni_maya_empty_response_error(self):
        """EmptyResponseError from gateway is caught."""
        gateway = FakeGateway(exception=EmptyResponseError("empty"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "empty" in result.error.lower()

    def test_triveni_maya_truncated_response(self):
        """TruncatedResponseError is caught and sanitized."""
        gateway = FakeGateway(exception=TruncatedResponseError("truncated", finish_reason="length"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "truncated" in result.error.lower()

    def test_triveni_maya_generic_triveni_error(self):
        """Base TriveniError is caught with a generic message."""
        gateway = FakeGateway(exception=TriveniError("internal detail"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "gateway error" in result.error.lower()
        assert "internal detail" not in result.error

    def test_triveni_maya_unexpected_exception(self):
        """Unexpected exceptions are caught with a generic message."""
        gateway = FakeGateway(exception=ValueError("unexpected detail with sk-key"))
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "unexpected" in result.error.lower()
        assert "sk-key" not in result.error
        assert "unexpected detail" not in result.error


class TestTriveniMayaAgentUsageAttribution:
    """Tests for usage attribution."""

    def test_triveni_maya_usage_captured(self):
        """LLMResponse is stored in last_usage after successful run."""
        response = make_response(input_tokens=200, output_tokens=400, total_tokens=600)
        gateway = FakeGateway(response=response)
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {})

        assert agent.last_usage is not None
        assert agent.last_usage.input_tokens == 200
        assert agent.last_usage.output_tokens == 400
        assert agent.last_usage.total_tokens == 600
        assert agent.last_usage.estimated_cost is not None

    def test_triveni_maya_usage_reset_on_failure(self):
        """last_usage is None after a failed run."""
        gateway = FakeGateway(exception=ProviderTimeoutError("timed out"))
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {})

        assert agent.last_usage is None

    def test_triveni_maya_no_duplicate_accounting(self):
        """The agent calls gateway.complete() exactly once per run."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {})

        assert gateway.call_count == 1


class TestTriveniMayaAgentCredentialLeakage:
    """Tests for credential leakage prevention."""

    def test_triveni_maya_no_credential_in_error(self):
        """Error messages must not contain API key patterns."""
        gateway = FakeGateway(
            exception=ProviderAuthError("Auth failed with key=sk-or-v1-abc123secretkey")
        )
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "sk-or-v1-abc123secretkey" not in result.error
        assert "sk-or" not in result.error
        assert "secretkey" not in result.error

    def test_triveni_maya_no_provider_detail_in_error(self):
        """Error messages must not contain raw provider exception details."""
        gateway = FakeGateway(
            exception=ProviderConnectionError("Connection to https://internal.url with key=sk-secret failed")
        )
        agent = TriveniMayaAgent(gateway=gateway)
        result = agent.run("Build a calculator", {})

        assert result.success is False
        assert "sk-secret" not in result.error
        assert "internal.url" not in result.error


class TestTriveniMayaAgentContextPropagation:
    """Tests for LLMRequestContext propagation."""

    def test_triveni_maya_context_has_agent_id(self):
        """LLMRequestContext is populated with agent_id='maya'."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {})

        assert gateway.last_context is not None
        assert gateway.last_context.agent_id == "maya"

    def test_triveni_maya_context_workflow_id(self):
        """workflow_id from context dict is passed to LLMRequestContext."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {"workflow_id": "wf-123"})

        assert gateway.last_context is not None
        assert gateway.last_context.workflow_id == "wf-123"

    def test_triveni_maya_context_correlation_id(self):
        """correlation_id from context dict is passed to LLMRequestContext."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {"correlation_id": "corr-456"})

        assert gateway.last_context is not None
        assert gateway.last_context.correlation_id == "corr-456"

    def test_triveni_maya_messages_built_correctly(self):
        """Messages include system prompt and user task."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)
        agent.run("Build a calculator", {})

        assert len(gateway.last_messages) == 2
        assert gateway.last_messages[0].role == "system"
        assert "Maya" in gateway.last_messages[0].content
        assert gateway.last_messages[1].role == "user"
        assert gateway.last_messages[1].content == "Build a calculator"


class TestTriveniMayaAgentProtocolCompliance:
    """Tests for AgentBackend protocol compliance."""

    def test_triveni_maya_satisfies_agent_backend(self):
        """TriveniMayaAgent satisfies the AgentBackend protocol."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)

        assert isinstance(agent, AgentBackend)

    def test_triveni_maya_gateway_validation(self):
        """Constructor rejects gateways without complete() method."""
        with pytest.raises(TypeError, match="LLMGateway"):
            TriveniMayaAgent(gateway="not a gateway")  # type: ignore


class TestTriveniMayaAgentSystemPrompt:
    """Tests for system prompt handling."""

    def test_triveni_maya_default_prompt_loaded(self):
        """Default system prompt is loaded from prompts/maya.md."""
        gateway = FakeGateway(response=make_response())
        agent = TriveniMayaAgent(gateway=gateway)

        assert agent._system_prompt is not None
        assert len(agent._system_prompt) > 0
        assert "Maya" in agent._system_prompt

    def test_triveni_maya_custom_prompt(self):
        """Custom system prompt is used when provided."""
        gateway = FakeGateway(response=make_response())
        custom = "You are a test design agent."
        agent = TriveniMayaAgent(gateway=gateway, system_prompt=custom)
        agent.run("Build a calculator", {})

        assert gateway.last_messages[0].content == custom


class TestTriveniMayaAgentCLIIntegration:
    """Tests for CLI --maya triveni integration."""

    def test_cli_triveni_mode(self, monkeypatch):
        """CLI --maya triveni works (governed path with synthetic provider)."""
        from vishwakarma.cli import main
        from vishwakarma.triveni.interfaces import LLMMessage

        fake_response = make_response(content="## Plan from Triveni")

        # Since --maya triveni now uses GovernedBrahma, we need to
        # mock the governed path. The easiest way is to mock
        # GovernedBrahma to return a Brahma with a TriveniMayaAgent
        # backed by a fake gateway.
        from vishwakarma.graph import Brahma
        from vishwakarma.agents.triveni_maya import TriveniMayaAgent
        from vishwakarma.agents.hanuman import HanumanAgent

        class FakeGateway:
            def complete(self, profile, messages, context=None):
                return fake_response

        class MockGovernedBrahma:
            def create_orchestrator(self, requirement, **kwargs):
                return Brahma(
                    design_agent=TriveniMayaAgent(gateway=FakeGateway(), profile="architect"),
                    coding_agent=HanumanAgent(),
                )

        import vishwakarma.governed as governed_mod
        original_governed = governed_mod.GovernedBrahma
        governed_mod.GovernedBrahma = MockGovernedBrahma

        try:
            result = main(["Build a calculator", "--maya", "triveni"])
        finally:
            governed_mod.GovernedBrahma = original_governed

        assert result["status"] == "completed"
        assert "Plan from Triveni" in result["plan"]

    def test_cli_mock_still_default(self):
        """Default --maya mode is still mock."""
        from vishwakarma.cli import main

        result = main(["Build a calculator"])

        assert result["status"] == "completed"
        assert result["plan"]  # Mock Maya returns a predefined plan

    def test_cli_llm_still_works(self, monkeypatch):
        """--maya llm still works (backward compatibility)."""
        from vishwakarma.cli import main

        # Don't actually call the API — just verify the choice is accepted
        # and constructs LLMMayaAgent (which will fail without creds)
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        result = main(["Build a calculator", "--maya", "llm"])

        # LLMMayaAgent returns failure when no API key
        assert result["status"] == "failed"


# --- Integration test (opt-in) ---


@pytest.mark.skipif(
    not os.environ.get("VISHWAKARMA_INTEGRATION_TEST"),
    reason="Set VISHWAKARMA_INTEGRATION_TEST=1 and OPENROUTER_API_KEY to run integration tests",
)
class TestTriveniMayaIntegration:
    """Integration tests requiring explicit opt-in.

    These tests make real API calls through EmbeddedTriveni to OpenRouter.
    Set VISHWAKARMA_INTEGRATION_TEST=1 and a valid OPENROUTER_API_KEY.
    """

    def test_triveni_maya_integration(self):
        """Live integration: make one real call through Triveni to OpenRouter."""
        from vishwakarma.triveni import EmbeddedTriveni, ProfileRegistry

        registry = ProfileRegistry()
        triveni = EmbeddedTriveni(profile_registry=registry)
        agent = TriveniMayaAgent(gateway=triveni, profile="architect")
        result = agent.run("Build a simple calculator app", {})

        assert result.success is True
        assert len(result.output) > 0
        assert agent.last_usage is not None
        assert agent.last_usage.total_tokens is not None
        assert agent.last_usage.total_tokens > 0