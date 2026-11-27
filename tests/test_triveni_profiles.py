"""Tests for Triveni profile registry."""

import pytest
from pathlib import Path

from vishwakarma.triveni.profiles import ProfileRegistry, ProfileConfig
from vishwakarma.triveni.exceptions import (
    UnknownProfileError,
    DisabledProfileError,
    InvalidConfigurationError,
)


CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "triveni.yaml"
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "src" / "vishwakarma" / "triveni" / "default_profiles.yaml"


class TestProfileRegistryLoading:
    """Tests for configuration loading."""

    def test_loads_from_project_config(self):
        """Should load profiles from the project config file."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        assert len(registry.list_profiles()) >= 3

    def test_loads_from_default_bundled_config(self):
        """Should load profiles from the default bundled config."""
        registry = ProfileRegistry()
        assert len(registry.list_profiles()) >= 3

    def test_profile_names(self):
        """Should have architect, coding, economical profiles."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        names = set(registry.list_profiles().keys())
        assert "architect" in names
        assert "coding" in names
        assert "economical" in names

    def test_architect_profile_config(self):
        """Architect profile should have correct configuration."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        config = registry.get("architect")
        assert config.enabled is True
        assert config.model == "openrouter/z-ai/glm-5.2"
        assert config.credential_ref == "OPENROUTER_API_KEY"
        assert config.max_tokens == 4096
        assert config.timeout == 60
        assert config.retries == 0

    def test_coding_profile_config(self):
        """Coding profile should have correct configuration."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        config = registry.get("coding")
        assert config.enabled is True
        assert config.model == "openrouter/z-ai/glm-5.2"
        assert config.max_tokens == 8192
        assert config.timeout == 120

    def test_economical_profile_disabled(self):
        """Economical profile should be disabled."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        profiles = registry.list_profiles()
        assert profiles["economical"].enabled is False


class TestProfileRegistryEnabledDisabled:
    """Tests for enabled/disabled profile behavior."""

    def test_get_enabled_profile(self):
        """get() should return enabled profiles."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        config = registry.get("architect")
        assert config.enabled is True

    def test_get_disabled_profile_raises(self):
        """get() should raise DisabledProfileError for disabled profiles."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        with pytest.raises(DisabledProfileError):
            registry.get("economical")

    def test_list_enabled_profiles_excludes_disabled(self):
        """list_enabled_profiles should exclude disabled profiles."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        enabled = registry.list_enabled_profiles()
        assert "economical" not in enabled
        assert "architect" in enabled
        assert "coding" in enabled


class TestProfileRegistryUnknown:
    """Tests for unknown profile handling."""

    def test_get_unknown_profile_raises(self):
        """get() should raise UnknownProfileError for unknown names."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        with pytest.raises(UnknownProfileError, match="Unknown"):
            registry.get("nonexistent")


class TestProfileRegistryValidation:
    """Tests for configuration validation."""

    def test_missing_config_file_raises(self, tmp_path):
        """Should raise InvalidConfigurationError for missing file."""
        with pytest.raises(InvalidConfigurationError):
            ProfileRegistry(config_path=tmp_path / "nonexistent.yaml")

    def test_enabled_profile_missing_model_raises(self, tmp_path):
        """Enabled profile without model should raise."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            "profiles:\n"
            "  bad:\n"
            "    enabled: true\n"
            "    credential_ref: OPENROUTER_API_KEY\n"
            "    max_tokens: 4096\n"
            "    timeout: 60\n"
            "    retries: 0\n"
        )
        with pytest.raises(InvalidConfigurationError, match="model"):
            ProfileRegistry(config_path=config_file)

    def test_enabled_profile_missing_credential_raises(self, tmp_path):
        """Enabled profile without credential_ref should raise."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            "profiles:\n"
            "  bad:\n"
            "    enabled: true\n"
            "    model: openrouter/z-ai/glm-5.2\n"
            "    max_tokens: 4096\n"
            "    timeout: 60\n"
            "    retries: 0\n"
        )
        with pytest.raises(InvalidConfigurationError, match="credential"):
            ProfileRegistry(config_path=config_file)

    def test_enabled_profile_missing_max_tokens_raises(self, tmp_path):
        """Enabled profile without max_tokens should raise."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            "profiles:\n"
            "  bad:\n"
            "    enabled: true\n"
            "    model: openrouter/z-ai/glm-5.2\n"
            "    credential_ref: OPENROUTER_API_KEY\n"
            "    timeout: 60\n"
            "    retries: 0\n"
        )
        with pytest.raises(InvalidConfigurationError, match="max_tokens"):
            ProfileRegistry(config_path=config_file)

    def test_invalid_max_tokens_raises(self, tmp_path):
        """Non-positive max_tokens should raise."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            "profiles:\n"
            "  bad:\n"
            "    enabled: true\n"
            "    model: openrouter/z-ai/glm-5.2\n"
            "    credential_ref: OPENROUTER_API_KEY\n"
            "    max_tokens: 0\n"
            "    timeout: 60\n"
            "    retries: 0\n"
        )
        with pytest.raises(InvalidConfigurationError, match="max_tokens"):
            ProfileRegistry(config_path=config_file)

    def test_invalid_timeout_raises(self, tmp_path):
        """Non-positive timeout should raise."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            "profiles:\n"
            "  bad:\n"
            "    enabled: true\n"
            "    model: openrouter/z-ai/glm-5.2\n"
            "    credential_ref: OPENROUTER_API_KEY\n"
            "    max_tokens: 4096\n"
            "    timeout: 0\n"
            "    retries: 0\n"
        )
        with pytest.raises(InvalidConfigurationError, match="timeout"):
            ProfileRegistry(config_path=config_file)

    def test_retries_must_be_zero(self, tmp_path):
        """Non-zero retries should raise."""
        config_file = tmp_path / "config.yaml"
        config_file.write_text(
            "profiles:\n"
            "  bad:\n"
            "    enabled: true\n"
            "    model: openrouter/z-ai/glm-5.2\n"
            "    credential_ref: OPENROUTER_API_KEY\n"
            "    max_tokens: 4096\n"
            "    timeout: 60\n"
            "    retries: 3\n"
        )
        with pytest.raises(InvalidConfigurationError, match="retries"):
            ProfileRegistry(config_path=config_file)


class TestProfileRegistrySharedCredentials:
    """Tests for shared credential references."""

    def test_multiple_profiles_share_credential(self):
        """Multiple profiles should reference the same credential."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        arch = registry.get("architect")
        coding = registry.get("coding")
        assert arch.credential_ref == coding.credential_ref == "OPENROUTER_API_KEY"


class TestProfileRegistryAgentMappings:
    """Tests for agent-to-profile mappings."""

    def test_agent_mapping_maya(self):
        """Maya should be mapped to architect."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        assert registry.get_agent_profile("maya") == "architect"

    def test_agent_mapping_hanuman(self):
        """Hanuman should be mapped to coding."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        assert registry.get_agent_profile("hanuman") == "coding"

    def test_unknown_agent_raises(self):
        """Unknown agent should raise UnknownProfileError."""
        registry = ProfileRegistry(config_path=CONFIG_PATH)
        with pytest.raises(UnknownProfileError, match="agent"):
            registry.get_agent_profile("nonexistent_agent")