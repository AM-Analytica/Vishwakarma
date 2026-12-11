"""Policy schema models for Dharma.

Frozen dataclasses representing the validated, immutable policy
snapshot loaded from dharma-policy.yaml. All collections use
immutable types (tuples, MappingProxyType) to enforce recursive
immutability.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Optional


@dataclass(frozen=True)
class CapabilityEntry:
    """A single capability rule (allow or deny).

    Attributes:
        action: Action name or suffix wildcard (e.g., 'llm.inference', '*.modify').
        resource: Optional resource name reference.
        values: Tuple of allowed values (for llm_profile).
        sandbox_level: Optional minimum sandbox level (for code.execute).
    """

    action: str
    resource: Optional[str] = None
    values: tuple[str, ...] = field(default_factory=tuple)
    sandbox_level: Optional[str] = None

    def matches_action(self, action: str) -> bool:
        """Check if this entry's action pattern matches the given action."""
        if self.action == action:
            return True
        if "*" in self.action:
            # Suffix wildcard only: 'file.*' matches 'file.read', 'file.write'
            # '*.modify' matches 'policy.modify', 'config.modify'
            parts = self.action.split("*")
            if len(parts) == 2:
                prefix, suffix = parts
                return action.startswith(prefix) and action.endswith(suffix) and len(action) >= len(prefix) + len(suffix)
        return False


@dataclass(frozen=True)
class ActionDefinition:
    """Definition of a registered action.

    Attributes:
        name: Action name (e.g., 'llm.inference').
        description: Human-readable description.
        requires: Tuple of required request fields.
        requires_resource: Whether a resource is required.
        requires_approval: Whether human approval is required.
        agents_allowed: Tuple of agent IDs allowed, or empty for 'no agents'.
    """

    name: str
    description: str = ""
    requires: tuple[str, ...] = field(default_factory=tuple)
    requires_resource: bool = False
    requires_approval: bool = False
    agents_allowed: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_prohibited(self) -> bool:
        """True if no agents are allowed to request this action."""
        return len(self.agents_allowed) == 0


@dataclass(frozen=True)
class ResourceDefinition:
    """Definition of a registered resource type.

    Attributes:
        name: Resource name (e.g., 'llm_profile', 'worktree').
        type: Resource type ('llm_profile', 'filesystem_path', 'credential', 'git_ref').
        values: Tuple of allowed values (for llm_profile, git_ref).
        pattern: Glob pattern (for filesystem_path).
        write: 'deny' or None.
        agent_access: 'deny' or None.
        names: Tuple of credential names (for credential type).
    """

    name: str
    type: str
    values: tuple[str, ...] = field(default_factory=tuple)
    pattern: Optional[str] = None
    write: Optional[str] = None
    agent_access: Optional[str] = None
    names: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AgentDefinition:
    """Definition of an agent in the policy.

    Attributes:
        name: Agent name (e.g., 'maya', 'hanuman').
        description: Human-readable description.
        autonomy_level: Maximum permitted autonomy level (0-3).
        allow: Tuple of CapabilityEntry (allow rules).
        deny: Tuple of CapabilityEntry (deny rules).
        max_tokens_per_task: Optional token budget per task.
        max_cost_microdollars: Optional cost budget in microdollars.
        max_execution_time_seconds: Optional wall-clock limit.
    """

    name: str
    description: str = ""
    autonomy_level: int = 0
    allow: tuple[CapabilityEntry, ...] = field(default_factory=tuple)
    deny: tuple[CapabilityEntry, ...] = field(default_factory=tuple)
    max_tokens_per_task: Optional[int] = None
    max_cost_microdollars: Optional[int] = None
    max_execution_time_seconds: Optional[int] = None


@dataclass(frozen=True)
class AutonomyRestriction:
    """A global denial that applies at all autonomy levels.

    Attributes:
        action: Action name or wildcard.
        resource: Optional resource name.
        reason: Human-readable reason.
    """

    action: str
    resource: Optional[str] = None
    reason: str = ""


@dataclass(frozen=True)
class AutonomyLevelDefinition:
    """Definition of an autonomy level (L0-L3).

    Attributes:
        name: Level name (e.g., 'L0_confined').
        description: Human-readable description.
        shell_access: 'none', 'allowlist', or 'extended_allowlist'.
        network_access: 'none' or 'allowlist'.
        requires_approval_for: Tuple of action types requiring approval.
    """

    name: str
    description: str = ""
    shell_access: str = "none"
    network_access: str = "none"
    requires_approval_for: tuple[str, ...] = field(default_factory=tuple)

    def permits(self, action_type: str) -> bool:
        """Check if this level permits the given action type.

        This is a coarse check — the fine-grained allow/deny
        in agent definitions is the primary authorization.
        """
        # L0: only brokered llm.inference and file.read in worktree
        if "L0" in self.name:
            return action_type in ("llm.inference", "file.read")
        # L1+: all action types permitted (subject to agent allow/deny)
        return True


@dataclass(frozen=True)
class PolicySnapshot:
    """Immutable, validated policy snapshot.

    Loaded at Dharma initialization and frozen. No mutation possible
    after construction. All mappings are wrapped in MappingProxyType
    (read-only views) to enforce recursive immutability of nested
    collections.

    Attributes:
        schema_version: Schema version string.
        policy_version: Policy version string.
        actions: Read-only mapping of action name to ActionDefinition.
        resources: Read-only mapping of resource name to ResourceDefinition.
        agents: Read-only mapping of agent name to AgentDefinition.
        autonomy_restrictions: Tuple of AutonomyRestriction.
        autonomy_levels: Read-only mapping of level name to AutonomyLevelDefinition.
        fail_closed: Read-only mapping of fail_closed key to 'deny'.
    """

    schema_version: str
    policy_version: str
    actions: Mapping[str, ActionDefinition] = field(default_factory=dict)
    resources: Mapping[str, ResourceDefinition] = field(default_factory=dict)
    agents: Mapping[str, AgentDefinition] = field(default_factory=dict)
    autonomy_restrictions: tuple[AutonomyRestriction, ...] = field(default_factory=tuple)
    autonomy_levels: Mapping[str, AutonomyLevelDefinition] = field(default_factory=dict)
    fail_closed: Mapping[str, str] = field(default_factory=dict)

    @property
    def is_loaded(self) -> bool:
        """True if the snapshot has been populated with valid data."""
        return bool(self.actions) and bool(self.agents)