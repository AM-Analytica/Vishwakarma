"""Tests for Triveni configuration validation.

These tests validate the Triveni infrastructure configuration files
without requiring Docker, LiteLLM, or any LLM API calls.

Covers:
- Valid LiteLLM configuration structure
- Correct profile aliases and provider/model mappings
- Multiple profiles sharing the same provider credential
- No hardcoded credentials in config.yaml
- Docker Compose: port binding, image pinning, health check
- .env.example: placeholders only, no real credentials
- .gitignore: .env excluded from version control
"""

import os
import re
from pathlib import Path

import pytest
import yaml


# ── Path helpers ─────────────────────────────────────────────────

TRIVENI_DIR = Path(__file__).resolve().parent.parent / "infrastructure" / "triveni"
PROJECT_DIR = Path(__file__).resolve().parent.parent


def _load_config():
    """Load and parse config.yaml."""
    config_path = TRIVENI_DIR / "config.yaml"
    with open(config_path) as f:
        return yaml.safe_load(f)


def _load_env_example():
    """Load .env.example contents."""
    env_path = TRIVENI_DIR / ".env.example"
    return env_path.read_text()


def _load_gitignore():
    """Load .gitignore contents."""
    return (PROJECT_DIR / ".gitignore").read_text()


def _load_docker_compose():
    """Load and parse docker-compose.yml."""
    dc_path = TRIVENI_DIR / "docker-compose.yml"
    with open(dc_path) as f:
        return yaml.safe_load(f)


# ── Config.yaml validation ───────────────────────────────────────


class TestConfigYaml:
    """Tests for Triveni config.yaml."""

    def test_config_is_valid_yaml(self):
        """config.yaml should be valid YAML."""
        config = _load_config()
        assert isinstance(config, dict)

    def test_config_has_model_list(self):
        """config.yaml should have a model_list key."""
        config = _load_config()
        assert "model_list" in config
        assert isinstance(config["model_list"], list)
        assert len(config["model_list"]) >= 3  # architect, coding, economical

    def test_profile_names_exist(self):
        """All three required profiles should be present."""
        config = _load_config()
        names = [entry["model_name"] for entry in config["model_list"]]
        assert "architect" in names
        assert "coding" in names
        assert "economical" in names

    @pytest.mark.parametrize("profile", ["architect", "coding", "economical"])
    def test_profile_has_litellm_params(self, profile):
        """Each profile should have litellm_params with required fields."""
        config = _load_config()
        entry = next(e for e in config["model_list"] if e["model_name"] == profile)
        params = entry["litellm_params"]
        assert "model" in params
        assert "api_key" in params
        assert "max_tokens" in params
        assert "timeout" in params
        assert "num_retries" in params

    def test_profiles_use_openrouter_provider(self):
        """Architect and coding profiles should use openrouter/ prefix."""
        config = _load_config()
        for entry in config["model_list"]:
            if entry["model_name"] in ("architect", "coding"):
                model = entry["litellm_params"]["model"]
                assert model.startswith("openrouter/"), (
                    f"Profile '{entry['model_name']}' model should start with 'openrouter/'"
                )

    def test_architect_profile_config(self):
        """Architect profile should have the correct configuration."""
        config = _load_config()
        entry = next(e for e in config["model_list"] if e["model_name"] == "architect")
        params = entry["litellm_params"]
        assert params["model"] == "openrouter/z-ai/glm-5.2"
        assert params["max_tokens"] == 4096
        assert params["timeout"] == 60
        assert params["num_retries"] == 0

    def test_coding_profile_config(self):
        """Coding profile should have the correct configuration."""
        config = _load_config()
        entry = next(e for e in config["model_list"] if e["model_name"] == "coding")
        params = entry["litellm_params"]
        assert params["model"] == "openrouter/z-ai/glm-5.2"
        assert params["max_tokens"] == 8192
        assert params["timeout"] == 120
        assert params["num_retries"] == 0

    def test_economical_profile_config(self):
        """Economical profile should have the correct configuration."""
        config = _load_config()
        entry = next(e for e in config["model_list"] if e["model_name"] == "economical")
        params = entry["litellm_params"]
        assert params["max_tokens"] == 2048
        assert params["timeout"] == 60
        assert params["num_retries"] == 0

    def test_profiles_share_same_credential_reference(self):
        """Multiple profiles should reference the same env var for credentials."""
        config = _load_config()
        keys = set()
        for entry in config["model_list"]:
            api_key = entry["litellm_params"]["api_key"]
            assert api_key.startswith("os.environ/"), (
                f"Profile '{entry['model_name']}' api_key should reference env var"
            )
            keys.add(api_key)
        # All three profiles should use the same credential reference
        assert len(keys) == 1, f"Expected all profiles to share one credential, got {keys}"
        assert "OPENROUTER_API_KEY" in next(iter(keys))

    def test_no_hardcoded_credentials(self):
        """config.yaml must not contain hardcoded API keys."""
        config_path = TRIVENI_DIR / "config.yaml"
        content = config_path.read_text()
        # Check for common API key patterns
        assert "sk-or-v1-" not in content, "Hardcoded OpenRouter key found in config.yaml"
        assert "sk-ant-" not in content, "Hardcoded Anthropic key found in config.yaml"
        assert not re.search(r"sk-[a-zA-Z0-9]{20,}", content), (
            "Hardcoded API key pattern found in config.yaml"
        )

    def test_no_literal_api_key_values(self):
        """No api_key field should contain a literal key value."""
        config = _load_config()
        for entry in config["model_list"]:
            api_key = entry["litellm_params"]["api_key"]
            assert api_key.startswith("os.environ/"), (
                f"api_key in profile '{entry['model_name']}' must use os.environ/ reference"
            )

    def test_has_litellm_settings(self):
        """config.yaml should have litellm_settings."""
        config = _load_config()
        assert "litellm_settings" in config

    def test_has_general_settings_with_master_key(self):
        """config.yaml should have general_settings with master_key from env."""
        config = _load_config()
        assert "general_settings" in config
        assert "master_key" in config["general_settings"]
        assert "TRIVENI_MASTER_KEY" in config["general_settings"]["master_key"]

    def test_no_database_or_redis(self):
        """config.yaml should not configure a database or Redis."""
        config = _load_config()
        # Check that no top-level config keys reference database or Redis
        config_str = str(config).lower()
        assert "database_url" not in config_str, "Database URL found in config"
        assert "redis_url" not in config_str, "Redis URL found in config"
        assert "redis_host" not in config_str, "Redis host found in config"


# ── .env.example validation ──────────────────────────────────────


class TestEnvExample:
    """Tests for .env.example."""

    def test_env_example_exists(self):
        """ .env.example should exist."""
        assert (TRIVENI_DIR / ".env.example").exists()

    def test_env_example_has_openrouter_placeholder(self):
        """ .env.example should have an OPENROUTER_API_KEY placeholder."""
        content = _load_env_example()
        assert "OPENROUTER_API_KEY=" in content

    def test_env_example_has_master_key_placeholder(self):
        """ .env.example should have a TRIVENI_MASTER_KEY placeholder."""
        content = _load_env_example()
        assert "TRIVENI_MASTER_KEY=" in content

    def test_env_example_has_no_real_keys(self):
        """ .env.example must not contain real API keys."""
        content = _load_env_example()
        # Check for patterns that look like real keys (longer than placeholder text)
        # Real OpenRouter keys: sk-or-v1- followed by 20+ alphanumeric chars
        assert not re.search(r"sk-or-v1-[a-zA-Z0-9]{20,}", content), (
            "Real OpenRouter key found in .env.example"
        )
        # Real Anthropic keys: sk-ant- followed by 20+ alphanumeric chars
        assert not re.search(r"sk-ant-[a-zA-Z0-9]{20,}", content), (
            "Real Anthropic key found in .env.example"
        )

    def test_env_example_has_replace_placeholders(self):
        """ .env.example values should contain REPLACE or placeholder text."""
        content = _load_env_example()
        assert "REPLACE" in content.upper(), (
            ".env.example should use REPLACE placeholders, not real values"
        )


# ── .gitignore validation ────────────────────────────────────────


class TestGitignore:
    """Tests for .gitignore."""

    def test_env_is_ignored(self):
        """ .env should be in .gitignore."""
        gitignore = _load_gitignore()
        assert "infrastructure/triveni/.env" in gitignore

    def test_env_logs_are_ignored(self):
        """Triveni .log files should be in .gitignore."""
        gitignore = _load_gitignore()
        assert "infrastructure/triveni/*.log" in gitignore


# ── Docker Compose validation ────────────────────────────────────


class TestDockerCompose:
    """Tests for docker-compose.yml."""

    def test_compose_is_valid_yaml(self):
        """docker-compose.yml should be valid YAML."""
        dc = _load_docker_compose()
        assert isinstance(dc, dict)

    def test_compose_has_triveni_service(self):
        """docker-compose.yml should have a triveni service."""
        dc = _load_docker_compose()
        assert "services" in dc
        assert "triveni" in dc["services"]

    def test_image_is_pinned(self):
        """The LiteLLM image should be pinned to a specific version, not latest."""
        dc = _load_docker_compose()
        image = dc["services"]["triveni"]["image"]
        assert "v" in image, f"Image should be version-pinned: {image}"
        assert ":latest" not in image, "Image must not use :latest"
        assert ":main" not in image, "Image must not use :main"
        # Should be a specific version tag
        assert re.search(r":v\d+\.\d+\.\d+", image), (
            f"Image should be pinned to vX.Y.Z: {image}"
        )

    def test_port_bound_to_localhost(self):
        """Port should be bound to 127.0.0.1 only."""
        dc = _load_docker_compose()
        ports = dc["services"]["triveni"]["ports"]
        port_str = str(ports[0])
        assert "127.0.0.1" in port_str, (
            f"Port must bind to 127.0.0.1: {port_str}"
        )

    def test_has_healthcheck(self):
        """Service should have a health check."""
        dc = _load_docker_compose()
        service = dc["services"]["triveni"]
        assert "healthcheck" in service
        assert "test" in service["healthcheck"]

    def test_healthcheck_uses_health_endpoint(self):
        """Health check should use the /health endpoint, not a paid call."""
        dc = _load_docker_compose()
        test = dc["services"]["triveni"]["healthcheck"]["test"]
        test_str = str(test)
        assert "/health" in test_str, (
            f"Health check should use /health endpoint: {test_str}"
        )

    def test_config_volume_mounted(self):
        """config.yaml should be mounted as a volume."""
        dc = _load_docker_compose()
        volumes = dc["services"]["triveni"]["volumes"]
        assert any("config.yaml" in str(v) for v in volumes), (
            "config.yaml should be mounted as a volume"
        )

    def test_uses_env_file(self):
        """Service should use env_file for credentials."""
        dc = _load_docker_compose()
        assert "env_file" in dc["services"]["triveni"]
        assert ".env" in str(dc["services"]["triveni"]["env_file"])

    def test_no_postgres_or_redis(self):
        """docker-compose.yml should not include PostgreSQL or Redis."""
        dc = _load_docker_compose()
        services = dc.get("services", {})
        for name in services:
            assert "postgres" not in name.lower(), "PostgreSQL service found"
            assert "redis" not in name.lower(), "Redis service found"


# ── Regression: existing tests ────────────────────────────────────


class TestRegression:
    """Ensure existing Vishwakarma tests still pass."""

    def test_mock_maya_still_works(self):
        """Mock MayaAgent should work without Triveni or Docker."""
        from vishwakarma.agents.maya import MayaAgent
        from vishwakarma.agents.base import AgentResult
        agent = MayaAgent()
        result = agent.run("test requirement", {})
        assert isinstance(result, AgentResult)
        assert result.success is True

    def test_mock_hanuman_still_works(self):
        """Mock HanumanAgent should work without Triveni or Docker."""
        from vishwakarma.agents.hanuman import HanumanAgent
        from vishwakarma.agents.base import AgentResult
        agent = HanumanAgent()
        result = agent.run("test plan", {})
        assert isinstance(result, AgentResult)
        assert result.success is True

    def test_brahma_mock_workflow_still_works(self):
        """Brahma with mock agents should complete without Triveni."""
        from vishwakarma.graph import Brahma
        from vishwakarma.agents.maya import MayaAgent
        from vishwakarma.agents.hanuman import HanumanAgent
        brahma = Brahma(design_agent=MayaAgent(), coding_agent=HanumanAgent())
        result = brahma.run("test requirement")
        assert result["status"] == "completed"