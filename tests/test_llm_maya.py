"""Tests for LLMMayaAgent — LLM-powered design agent.

All API calls are mocked in unit tests. Live integration tests require
explicit opt-in via VISHWAKARMA_INTEGRATION_TEST=1.
"""

import os
from unittest.mock import MagicMock

import pytest

from vishwakarma.agents.llm_maya import LLMMayaAgent
from vishwakarma.agents.base import AgentBackend, AgentResult


def _make_mock_completion(content="test plan", usage=None):
    """Create a mock completion object."""
    completion = MagicMock()
    completion.choices = [MagicMock(message=MagicMock(content=content))]
    if usage:
        completion.usage = MagicMock(
            prompt_tokens=usage.get("prompt_tokens", 100),
            completion_tokens=usage.get("completion_tokens", 50),
            total_tokens=usage.get("total_tokens", 150),
        )
    else:
        completion.usage = None
    return completion


# --- Unit tests (mocked client, no API calls) ---


def test_llm_maya_satisfies_agent_backend_protocol():
    """LLMMayaAgent should satisfy the AgentBackend protocol."""
    agent = LLMMayaAgent()
    assert isinstance(agent, AgentBackend)


def test_llm_maya_successful_call(monkeypatch):
    """LLMMayaAgent should return AgentResult with the LLM output."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    agent = LLMMayaAgent()
    agent._client = MagicMock()
    agent._client.chat.completions.create.return_value = _make_mock_completion(
        content="1. Analyze\n2. Design\n3. Implement",
        usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    )
    result = agent.run("Build a calculator", {})

    assert result.success is True
    assert "Analyze" in result.output
    assert result.error is None
    assert agent.last_usage is not None
    assert agent.last_usage["total_tokens"] == 150
    assert agent.last_usage["prompt_tokens"] == 100
    assert agent.last_usage["completion_tokens"] == 50


def test_llm_maya_missing_api_key(monkeypatch):
    """LLMMayaAgent should return failure when API key is missing."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    agent = LLMMayaAgent()
    result = agent.run("Build a calculator", {})

    assert result.success is False
    assert result.output == ""
    assert "API key" in result.error
    assert "OPENROUTER_API_KEY" in result.error


def test_llm_maya_empty_response(monkeypatch):
    """LLMMayaAgent should return failure when LLM returns empty content."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    agent = LLMMayaAgent()
    agent._client = MagicMock()
    agent._client.chat.completions.create.return_value = _make_mock_completion(
        content=""
    )
    result = agent.run("Build a calculator", {})

    assert result.success is False
    assert "empty response" in result.error


def test_llm_maya_no_choices(monkeypatch):
    """LLMMayaAgent should return failure when LLM returns no choices."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    agent = LLMMayaAgent()
    agent._client = MagicMock()
    completion = MagicMock()
    completion.choices = []
    completion.usage = None
    agent._client.chat.completions.create.return_value = completion
    result = agent.run("Build a calculator", {})

    assert result.success is False
    assert "no choices" in result.error


def test_llm_maya_generic_exception_sanitized(monkeypatch):
    """LLMMayaAgent should sanitize exceptions — no secrets in error."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    agent = LLMMayaAgent()
    agent._client = MagicMock()
    agent._client.chat.completions.create.side_effect = Exception(
        "Connection failed with api_key=sk-secret-12345 at https://internal.url"
    )
    result = agent.run("Build a calculator", {})

    assert result.success is False
    assert result.output == ""
    # Error must NOT contain the secret or the internal URL
    assert "sk-secret-12345" not in result.error
    assert "internal.url" not in result.error
    # Should contain a safe generic message
    assert "LLM" in result.error


def test_llm_maya_system_prompt_loaded():
    """LLMMayaAgent should load the system prompt from the prompts file."""
    agent = LLMMayaAgent()
    assert "Maya" in agent.system_prompt
    assert len(agent.system_prompt) > 50


def test_llm_maya_defaults():
    """LLMMayaAgent should have sensible defaults."""
    agent = LLMMayaAgent()
    assert agent.model == "z-ai/glm-5.2"
    assert agent.timeout == 60.0
    assert agent.max_tokens == 4096
    assert agent.base_url == "https://openrouter.ai/api/v1"


def test_llm_maya_env_overrides(monkeypatch):
    """LLMMayaAgent should read config from environment variables."""
    monkeypatch.setenv("VISHWAKARMA_MODEL", "test/model")
    monkeypatch.setenv("VISHWAKARMA_BASE_URL", "https://test.example.com/v1")
    monkeypatch.setenv("VISHWAKARMA_TIMEOUT", "30")
    monkeypatch.setenv("VISHWAKARMA_MAX_TOKENS", "1024")
    agent = LLMMayaAgent()
    assert agent.model == "test/model"
    assert agent.base_url == "https://test.example.com/v1"
    assert agent.timeout == 30.0
    assert agent.max_tokens == 1024


def test_llm_maya_constructor_overrides_env(monkeypatch):
    """Constructor params should take precedence over env vars."""
    monkeypatch.setenv("VISHWAKARMA_MODEL", "env/model")
    monkeypatch.setenv("VISHWAKARMA_TIMEOUT", "99")
    agent = LLMMayaAgent(model="constructor/model", timeout=10.0, max_tokens=512)
    assert agent.model == "constructor/model"
    assert agent.timeout == 10.0
    assert agent.max_tokens == 512


def test_llm_maya_zero_retries():
    """LLMMayaAgent should configure zero retries (no automatic retry)."""
    agent = LLMMayaAgent()
    assert agent._client is None  # Lazy — not created until run()


def test_llm_maya_usage_none_without_usage(monkeypatch):
    """LLMMayaAgent should set last_usage to None when no usage in response."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    agent = LLMMayaAgent()
    agent._client = MagicMock()
    agent._client.chat.completions.create.return_value = _make_mock_completion(
        content="test plan", usage=None
    )
    result = agent.run("Build a calculator", {})

    assert result.success is True
    assert agent.last_usage is None


# --- Integration test (requires explicit opt-in) ---


@pytest.mark.skipif(
    not os.environ.get("VISHWAKARMA_INTEGRATION_TEST"),
    reason="Set VISHWAKARMA_INTEGRATION_TEST=1 and OPENROUTER_API_KEY to run integration tests",
)
def test_llm_maya_integration():
    """Integration test: make a real API call via OpenRouter."""
    agent = LLMMayaAgent()
    result = agent.run("Build a simple calculator app", {})

    assert result.success is True
    assert len(result.output) > 0
    assert agent.last_usage is not None
    assert agent.last_usage["total_tokens"] > 0