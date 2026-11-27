"""Tests for Triveni usage tracking."""

import pytest

from vishwakarma.triveni.usage import UsageRecord
from vishwakarma.triveni.interfaces import LLMResponse, LLMRequestContext


class TestUsageRecord:
    """Tests for usage record data structure."""

    def test_usage_record_defaults(self):
        """UsageRecord should have correct defaults."""
        record = UsageRecord(profile="architect", model="openrouter/z-ai/glm-5.2")
        assert record.profile == "architect"
        assert record.model == "openrouter/z-ai/glm-5.2"
        assert record.status == "success"
        assert record.input_tokens is None
        assert record.output_tokens is None
        assert record.total_tokens is None
        assert record.request_duration_seconds is None
        assert record.estimated_cost is None
        assert record.actual_cost is None
        assert record.agent_id is None
        assert record.workflow_id is None
        assert record.correlation_id is None

    def test_usage_record_full(self):
        """UsageRecord should accept all fields."""
        record = UsageRecord(
            profile="architect",
            model="z-ai/glm-5.2",
            provider="openrouter",
            status="success",
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
            request_duration_seconds=1.5,
            estimated_cost=0.001,
            actual_cost=0.001,
            agent_id="maya",
            workflow_id="wf-123",
            correlation_id="corr-456",
        )
        assert record.input_tokens == 100
        assert record.output_tokens == 50
        assert record.total_tokens == 150
        assert record.estimated_cost == 0.001
        assert record.actual_cost == 0.001
        assert record.agent_id == "maya"


class TestLLMResponseUsage:
    """Tests for usage fields in LLMResponse."""

    def test_response_with_usage(self):
        """LLMResponse should carry usage metadata."""
        resp = LLMResponse(
            content="test response",
            profile="architect",
            model="z-ai/glm-5.2",
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
            request_duration_seconds=1.2,
            estimated_cost=0.001,
        )
        assert resp.input_tokens == 100
        assert resp.output_tokens == 50
        assert resp.total_tokens == 150
        assert resp.estimated_cost == 0.001

    def test_response_without_usage(self):
        """LLMResponse usage fields should be None when unavailable."""
        resp = LLMResponse(
            content="test response",
            profile="architect",
            model="z-ai/glm-5.2",
        )
        assert resp.input_tokens is None
        assert resp.output_tokens is None
        assert resp.total_tokens is None
        assert resp.estimated_cost is None
        assert resp.actual_cost is None

    def test_usage_isolation_between_responses(self):
        """Usage metadata should not leak between responses."""
        resp1 = LLMResponse(
            content="response 1",
            profile="architect",
            model="z-ai/glm-5.2",
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
        )
        resp2 = LLMResponse(
            content="response 2",
            profile="architect",
            model="z-ai/glm-5.2",
            input_tokens=200,
            output_tokens=100,
            total_tokens=300,
        )
        assert resp1.input_tokens == 100
        assert resp2.input_tokens == 200
        assert resp1.total_tokens != resp2.total_tokens