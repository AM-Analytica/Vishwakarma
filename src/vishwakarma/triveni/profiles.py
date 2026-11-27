"""LLM profile registry for Triveni.

Loads, validates, and resolves named LLM profiles from YAML configuration.
Profiles abstract provider-specific model identifiers, credentials, and
generation parameters behind stable names.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .exceptions import InvalidConfigurationError


@dataclass(frozen=True)
class ProfileConfig:
    """Configuration for a single LLM profile.

    Attributes:
        name: Unique profile name.
        enabled: Whether the profile is active.
        model: Provider-specific model identifier (required if enabled).
        credential_ref: Environment variable name for the API key (required if enabled).
        max_tokens: Maximum output tokens (required if enabled).
        timeout: Request timeout in seconds (required if enabled).
        retries: Number of automatic retries (required if enabled, must be 0).
        temperature: Optional sampling temperature.
    """

    name: str
    enabled: bool
    model: str | None = None
    credential_ref: str | None = None
    max_tokens: int | None = None
    timeout: float | None = None
    retries: int = 0
    temperature: float | None = None


class ProfileRegistry:
    """Registry of LLM profiles loaded from YAML configuration.

    Configuration is loaded at construction time. Changes to the configuration
    file after construction are not automatically picked up — a new
    ProfileRegistry must be created (or the application restarted).

    Configuration format (YAML):

        profiles:
          architect:
            enabled: true
            model: openrouter/z-ai/glm-5.2
            credential_ref: OPENROUTER_API_KEY
            max_tokens: 4096
            timeout: 60
            retries: 0
            temperature: 0.7

          economical:
            enabled: false

        agents:
          maya:
            profile: architect
          hanuman:
            profile: coding
    """

    def __init__(self, config_path: str | Path | None = None):
        """Load profiles from a YAML configuration file.

        Args:
            config_path: Path to the YAML config file. If None, loads the
                default bundled configuration from the package.

        Raises:
            InvalidConfigurationError: If the config file is missing or invalid.
        """
        if config_path is None:
            config_path = Path(__file__).parent / "default_profiles.yaml"
        self._config_path = Path(config_path)
        self._profiles: dict[str, ProfileConfig] = {}
        self._agent_mappings: dict[str, str] = {}
        self._load()
        self._validate()

    def _load(self) -> None:
        """Load and parse the YAML configuration file."""
        if not self._config_path.exists():
            raise InvalidConfigurationError(
                f"Configuration file not found: {self._config_path}"
            )
        with open(self._config_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
        if not isinstance(raw, dict):
            raise InvalidConfigurationError("Configuration root must be a mapping")

        profiles_data = raw.get("profiles", {})
        if not isinstance(profiles_data, dict):
            raise InvalidConfigurationError("'profiles' must be a mapping")

        for name, profile_data in profiles_data.items():
            if not isinstance(profile_data, dict):
                raise InvalidConfigurationError(
                    f"Profile '{name}' must be a mapping"
                )
            enabled = profile_data.get("enabled", False)
            self._profiles[name] = ProfileConfig(
                name=name,
                enabled=enabled,
                model=profile_data.get("model"),
                credential_ref=profile_data.get("credential_ref"),
                max_tokens=profile_data.get("max_tokens"),
                timeout=profile_data.get("timeout"),
                retries=profile_data.get("retries", 0),
                temperature=profile_data.get("temperature"),
            )

        agents_data = raw.get("agents", {})
        if isinstance(agents_data, dict):
            for agent_name, agent_data in agents_data.items():
                if isinstance(agent_data, dict) and "profile" in agent_data:
                    self._agent_mappings[agent_name] = agent_data["profile"]

    def _validate(self) -> None:
        """Validate all enabled profiles have required fields."""
        for name, config in self._profiles.items():
            if config.enabled:
                self._validate_enabled_profile(name, config)

    def _validate_enabled_profile(self, name: str, config: ProfileConfig) -> None:
        """Validate that an enabled profile has all required fields with valid values."""
        if not config.model:
            raise InvalidConfigurationError(
                f"Profile '{name}' is enabled but missing 'model'"
            )
        if not config.credential_ref:
            raise InvalidConfigurationError(
                f"Profile '{name}' is enabled but missing 'credential_ref'"
            )
        if config.max_tokens is None:
            raise InvalidConfigurationError(
                f"Profile '{name}' is enabled but missing 'max_tokens'"
            )
        if not isinstance(config.max_tokens, int) or config.max_tokens <= 0:
            raise InvalidConfigurationError(
                f"Profile '{name}' max_tokens must be a positive integer"
            )
        if config.timeout is None:
            raise InvalidConfigurationError(
                f"Profile '{name}' is enabled but missing 'timeout'"
            )
        if not isinstance(config.timeout, (int, float)) or config.timeout <= 0:
            raise InvalidConfigurationError(
                f"Profile '{name}' timeout must be a positive number"
            )
        if config.retries != 0:
            raise InvalidConfigurationError(
                f"Profile '{name}' retries must be 0 (automatic retries are disabled)"
            )

    def get(self, name: str) -> ProfileConfig:
        """Get a profile by name.

        Raises:
            UnknownProfileError: If the profile name is not registered.
            DisabledProfileError: If the profile is registered but not enabled.
        """
        from .exceptions import UnknownProfileError, DisabledProfileError

        if name not in self._profiles:
            raise UnknownProfileError(f"Unknown profile: '{name}'")
        config = self._profiles[name]
        if not config.enabled:
            raise DisabledProfileError(f"Profile '{name}' is not enabled")
        return config

    def list_profiles(self) -> dict[str, ProfileConfig]:
        """Return all registered profiles (enabled and disabled)."""
        return dict(self._profiles)

    def list_enabled_profiles(self) -> dict[str, ProfileConfig]:
        """Return only enabled profiles."""
        return {k: v for k, v in self._profiles.items() if v.enabled}

    def get_agent_profile(self, agent_name: str) -> str:
        """Get the profile name assigned to an agent.

        Raises:
            UnknownProfileError: If the agent has no profile mapping.
        """
        from .exceptions import UnknownProfileError

        if agent_name not in self._agent_mappings:
            raise UnknownProfileError(f"No profile mapping for agent '{agent_name}'")
        return self._agent_mappings[agent_name]