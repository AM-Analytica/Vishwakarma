"""Strict policy loader for Dharma.

Loads dharma-policy.yaml with strict validation:
- Unknown fields rejected
- Duplicate keys rejected (custom YAML loader)
- YAML tags rejected
- Anchors/aliases rejected
- Multi-document rejected
- All required fields checked
- Cross-references validated
- Wildcard patterns validated (suffix-only, must resolve)
- Credential detection does not reject redaction pattern definitions
"""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import Any, Optional

import yaml

from .models import (
    ActionDefinition,
    AgentDefinition,
    AutonomyLevelDefinition,
    AutonomyRestriction,
    CapabilityEntry,
    PolicySnapshot,
    ResourceDefinition,
)
from .exceptions import PolicyLoadError, PolicyValidationError


# ─── Custom YAML loader (rejects duplicates, tags, anchors) ───


class _NoDuplicateLoader(yaml.SafeLoader):
    """YAML loader that rejects duplicate keys, tags, and anchors."""

    def _check_duplicate(self, node, mapping):
        seen = set()
        for key_node, _ in mapping.value:
            if not isinstance(key_node, yaml.ScalarNode):
                continue
            key = key_node.value
            if key in seen:
                raise PolicyValidationError(f"Duplicate key: {key!r}")
            seen.add(key)

    def construct_mapping(self, node, deep=False):
        if isinstance(node, yaml.MappingNode):
            self._check_duplicate(node, node)
        return super().construct_mapping(node, deep=deep)

    def construct_undefined(self, node):
        raise PolicyValidationError(f"Unknown YAML tag: {node.tag!r}")

    def construct_object(self, node, deep=False):
        # Only check anchors on nodes that have the attribute
        anchor = getattr(node, "anchor", None)
        if anchor is not None:
            raise PolicyValidationError(f"YAML anchors/aliases not allowed: anchor={anchor!r}")
        return super().construct_object(node, deep=deep)


# ─── Credential pattern detection ──────────────────────────────

_CREDENTIAL_PATTERNS = [
    re.compile(r"^sk-or-v1-[a-zA-Z0-9]{20,}$"),
    re.compile(r"^sk-[a-zA-Z0-9]{32,}$"),
    re.compile(r"^ghp_[a-zA-Z0-9]{36,}$"),
]

_REDACTION_FIELD_NAMES = {"redact_patterns"}


def _looks_like_credential(value: str, field_name: str = "") -> bool:
    """Check if a string value looks like a real credential.

    Redaction pattern definitions (in 'redact_patterns' lists) are
    NOT credentials — they are patterns for detecting credentials.
    """
    if field_name in _REDACTION_FIELD_NAMES:
        return False
    for pat in _CREDENTIAL_PATTERNS:
        if pat.match(value):
            return True
    return False


# ─── Wildcard validation ───────────────────────────────────────

def _validate_wildcard(pattern: str, action_names: set[str]) -> None:
    """Validate a wildcard action pattern.

    Rules:
    - '*' as a suffix wildcard only (e.g., 'file.*', '*.modify')
    - No leading wildcards without a prefix
    - No middle wildcards
    - No '**', no regex, no character classes
    - Must resolve to at least one registered action
    """
    if "*" not in pattern:
        return  # Exact match, no validation needed

    if pattern == "*":
        raise PolicyValidationError(f"Wildcard pattern '*' is too broad: {pattern!r}")

    if pattern.startswith("*") and "." not in pattern[1:]:
        raise PolicyValidationError(f"Leading wildcard without separator: {pattern!r}")

    parts = pattern.split("*")
    if len(parts) > 2:
        raise PolicyValidationError(f"Multiple wildcards not allowed: {pattern!r}")

    if len(parts) == 2:
        prefix, suffix = parts
        # Check that at least one registered action matches
        matched = any(
            a.startswith(prefix) and a.endswith(suffix) and len(a) >= len(prefix) + len(suffix)
            for a in action_names
        )
        if not matched:
            raise PolicyValidationError(
                f"Wildcard pattern {pattern!r} does not match any registered action"
            )


# ─── Recursive credential scan ─────────────────────────────────

def _scan_for_credentials(obj: Any, field_name: str = "") -> None:
    """Recursively scan loaded YAML for credential-like values."""
    if isinstance(obj, str):
        if _looks_like_credential(obj, field_name):
            raise PolicyValidationError(f"Credential value detected in field {field_name!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _scan_for_credentials(v, str(k))
    elif isinstance(obj, list):
        for item in obj:
            _scan_for_credentials(item, field_name)


# ─── Required autonomy restrictions ────────────────────────────

_REQUIRED_GLOBAL_DENIALS = {
    "policy.modify",
    "credential.read",
    "audit.disable",
    "enforcement.bypass",
    "self.elevate",
    "pr.merge",
}

_REQUIRED_FAIL_CLOSED_KEYS = {
    "on_policy_error",
    "on_audit_error",
    "on_budget_exceeded",
    "on_credential_missing",
    "on_timeout",
    "on_unknown_action",
    "on_unknown_resource",
    "on_malformed_request",
    "on_missing_repository_context",
    "on_missing_task_context",
}

_REQUIRED_AUTONOMY_LEVELS = {
    "L0_confined",
    "L1_supervised",
    "L2_autonomous",
    "L3_trusted",
}

# Known top-level schema fields
_KNOWN_TOP_FIELDS = {
    "schema_version",
    "policy_version",
    "actions",
    "resources",
    "agents",
    "autonomy_restrictions",
    "autonomy_levels",
    "audit",
    "fail_closed",
    "credentials",
    "budget",
}

_KNOWN_ACTION_FIELDS = {"description", "requires", "requires_resource", "requires_approval", "agents_allowed"}

_KNOWN_RESOURCE_FIELDS = {"type", "values", "pattern", "write", "agent_access", "names"}

_KNOWN_AGENT_FIELDS = {"description", "autonomy_level", "capabilities", "budget"}
_KNOWN_AGENT_BUDGET_FIELDS = {
    "max_tokens_per_task",
    "max_cost_per_task_cents",
    "max_cost_microdollars",
    "max_execution_time_seconds",
}

_KNOWN_AUDIT_FIELDS = {
    "enabled",
    "log_path",
    "hash_chain",
    "redact_credentials",
    "redact_patterns",
    "retention_days",
    "fail_closed_on_persistence_error",
}

_KNOWN_CREDENTIAL_FIELDS = {"master_keys", "agent_access", "scoped_tokens", "env_var_scoping"}
_KNOWN_SCOPED_TOKEN_FIELDS = {"enabled", "issuer", "ttl_seconds", "non_delegation", "replay_protection"}
_KNOWN_ENV_VAR_FIELDS = {"role", "strip_from_subprocess"}

_KNOWN_BUDGET_FIELDS = {
    "preauthorization",
    "reservation_ttl_seconds",
    "reconcile_on_completion",
    "fail_closed_on_reservation_error",
}

_KNOWN_CAPABILITY_FIELDS = {"action", "resource", "values", "sandbox_level"}

_KNOWN_AUTONOMY_LEVEL_FIELDS = {
    "description",
    "file_access",
    "shell_access",
    "network_access",
    "requires_approval_for",
    "note",
}

_KNOWN_AUTONOMY_RESTRICTION_FIELDS = {"global_denials"}
_KNOWN_GLOBAL_DENIAL_FIELDS = {"action", "resource", "reason"}


# ─── Loader ────────────────────────────────────────────────────


class PolicyLoader:
    """Loads and strictly validates a dharma-policy.yaml file."""

    def load(self, path_or_stream) -> PolicySnapshot:
        """Load a policy file and return a validated, immutable snapshot.

        Args:
            path_or_stream: File path (str/Path) or file-like object.

        Returns:
            Frozen PolicySnapshot.

        Raises:
            PolicyLoadError: File cannot be read or parsed.
            PolicyValidationError: Policy fails strict validation.
        """
        if hasattr(path_or_stream, "read"):
            raw = path_or_stream.read()
            source_name = getattr(path_or_stream, "name", "<stream>")
        else:
            with open(path_or_stream, "r", encoding="utf-8") as f:
                raw = f.read()
            source_name = str(path_or_stream)

        # Reject multi-document YAML
        if "---\n" in raw or raw.startswith("---"):
            stripped = raw.strip()
            if stripped.count("---") > 0 and not stripped.startswith("#"):
                # Check if it's actually a multi-document (not just a comment line with ---)
                lines = stripped.split("\n")
                doc_markers = sum(1 for line in lines if line.strip() == "---")
                if doc_markers > 0:
                    raise PolicyLoadError("Multi-document YAML is not allowed", path=source_name)

        try:
            data = yaml.load(raw, Loader=_NoDuplicateLoader)
        except yaml.YAMLError as e:
            raise PolicyLoadError(f"YAML parse error: {e}", path=source_name) from e

        if data is None:
            raise PolicyLoadError("Empty policy file", path=source_name)
        if not isinstance(data, dict):
            raise PolicyLoadError("Policy root must be a mapping", path=source_name)

        # Check for unknown top-level fields
        for key in data:
            if key not in _KNOWN_TOP_FIELDS:
                raise PolicyValidationError(f"Unknown top-level field: {key!r}")

        # Scan for credentials (excluding redact_patterns)
        _scan_for_credentials(data)

        return self._validate(data, source_name)

    def _validate(self, data: dict, source: str) -> PolicySnapshot:
        """Validate the parsed data and build a PolicySnapshot."""

        # ── Required top-level fields ──
        for field in ("schema_version", "policy_version", "actions", "resources", "agents",
                       "autonomy_restrictions", "autonomy_levels", "audit", "fail_closed", "credentials"):
            if field not in data:
                raise PolicyValidationError(f"Missing required field: {field!r}")

        schema_version = data["schema_version"]
        if schema_version != "1.0":
            raise PolicyValidationError(f"Unsupported schema_version: {schema_version!r} (expected '1.0')")

        policy_version = data["policy_version"]
        if not isinstance(policy_version, str) or not policy_version:
            raise PolicyValidationError("policy_version must be a non-empty string")

        # ── Actions ──
        raw_actions = data["actions"]
        if not isinstance(raw_actions, dict) or not raw_actions:
            raise PolicyValidationError("actions must be a non-empty mapping")

        actions: dict[str, ActionDefinition] = {}
        for name, raw in raw_actions.items():
            if not isinstance(raw, dict):
                raise PolicyValidationError(f"Action {name!r} must be a mapping")
            for k in raw:
                if k not in _KNOWN_ACTION_FIELDS:
                    raise PolicyValidationError(f"Unknown field in action {name!r}: {k!r}")

            requires = tuple(raw.get("requires", ()))
            if not isinstance(requires, tuple):
                requires = tuple(requires)

            agents_allowed_raw = raw.get("agents_allowed")
            if agents_allowed_raw is None:
                agents_allowed = ("__all__",)
            else:
                agents_allowed = tuple(agents_allowed_raw)

            actions[name] = ActionDefinition(
                name=name,
                description=raw.get("description", ""),
                requires=requires,
                requires_resource=raw.get("requires_resource", False),
                requires_approval=raw.get("requires_approval", False),
                agents_allowed=agents_allowed,
            )

        action_names = set(actions.keys())

        # ── Resources ──
        raw_resources = data["resources"]
        if not isinstance(raw_resources, dict) or not raw_resources:
            raise PolicyValidationError("resources must be a non-empty mapping")

        resources: dict[str, ResourceDefinition] = {}
        for name, raw in raw_resources.items():
            if not isinstance(raw, dict):
                raise PolicyValidationError(f"Resource {name!r} must be a mapping")
            for k in raw:
                if k not in _KNOWN_RESOURCE_FIELDS:
                    raise PolicyValidationError(f"Unknown field in resource {name!r}: {k!r}")

            values = tuple(raw.get("values", ()))
            if not isinstance(values, tuple):
                values = tuple(values)

            resources[name] = ResourceDefinition(
                name=name,
                type=raw.get("type", ""),
                values=values,
                pattern=raw.get("pattern"),
                write=raw.get("write"),
                agent_access=raw.get("agent_access"),
                names=tuple(raw.get("names", ())),
            )

        # ── Agents ──
        raw_agents = data["agents"]
        if not isinstance(raw_agents, dict) or not raw_agents:
            raise PolicyValidationError("agents must be a non-empty mapping")

        agents: dict[str, AgentDefinition] = {}
        for name, raw in raw_agents.items():
            if not isinstance(raw, dict):
                raise PolicyValidationError(f"Agent {name!r} must be a mapping")
            for k in raw:
                if k not in _KNOWN_AGENT_FIELDS:
                    raise PolicyValidationError(f"Unknown field in agent {name!r}: {k!r}")

            autonomy_level = raw.get("autonomy_level", 0)
            if not isinstance(autonomy_level, int) or autonomy_level < 0 or autonomy_level > 3:
                raise PolicyValidationError(f"Agent {name!r}: autonomy_level must be 0-3, got {autonomy_level}")

            raw_caps = raw.get("capabilities", {})
            if not isinstance(raw_caps, dict):
                raise PolicyValidationError(f"Agent {name!r}: capabilities must be a mapping")

            allow_list = self._parse_capabilities(raw_caps.get("allow", []), "allow", name, action_names)
            deny_list = self._parse_capabilities(raw_caps.get("deny", []), "deny", name, action_names)

            # Cross-reference: non-wildcard actions in capabilities must exist
            for entry in (*allow_list, *deny_list):
                if "*" not in entry.action and entry.action not in action_names:
                    raise PolicyValidationError(
                        f"Agent {name!r}: action {entry.action!r} is not in the action registry"
                    )

            raw_budget = raw.get("budget", {})
            if not isinstance(raw_budget, dict):
                raise PolicyValidationError(f"Agent {name!r}: budget must be a mapping")
            for k in raw_budget:
                if k not in _KNOWN_AGENT_BUDGET_FIELDS:
                    raise PolicyValidationError(f"Unknown field in agent {name!r} budget: {k!r}")

            agents[name] = AgentDefinition(
                name=name,
                description=raw.get("description", ""),
                autonomy_level=autonomy_level,
                allow=allow_list,
                deny=deny_list,
                max_tokens_per_task=raw_budget.get("max_tokens_per_task"),
                max_cost_microdollars=raw_budget.get("max_cost_microdollars"),
                max_execution_time_seconds=raw_budget.get("max_execution_time_seconds"),
            )

        # ── Autonomy restrictions ──
        raw_restrictions = data["autonomy_restrictions"]
        if not isinstance(raw_restrictions, dict):
            raise PolicyValidationError("autonomy_restrictions must be a mapping")
        for k in raw_restrictions:
            if k not in _KNOWN_AUTONOMY_RESTRICTION_FIELDS:
                raise PolicyValidationError(f"Unknown field in autonomy_restrictions: {k!r}")

        raw_global_denials = raw_restrictions.get("global_denials", [])
        if not isinstance(raw_global_denials, list):
            raise PolicyValidationError("global_denials must be a list")

        denials: list[AutonomyRestriction] = []
        denial_actions: set[str] = set()
        for item in raw_global_denials:
            if not isinstance(item, dict):
                raise PolicyValidationError("Each global_denial must be a mapping")
            for k in item:
                if k not in _KNOWN_GLOBAL_DENIAL_FIELDS:
                    raise PolicyValidationError(f"Unknown field in global_denial: {k!r}")
            action = item.get("action", "")
            if not action:
                raise PolicyValidationError("global_denial missing 'action'")

            # Validate wildcard
            _validate_wildcard(action, action_names)

            denials.append(AutonomyRestriction(
                action=action,
                resource=item.get("resource"),
                reason=item.get("reason", ""),
            ))
            denial_actions.add(action)

        # Check required denials
        missing_denials = _REQUIRED_GLOBAL_DENIALS - denial_actions
        if missing_denials:
            raise PolicyValidationError(
                f"Missing required global denials: {missing_denials}"
            )

        # ── Autonomy levels ──
        raw_levels = data["autonomy_levels"]
        if not isinstance(raw_levels, dict):
            raise PolicyValidationError("autonomy_levels must be a mapping")

        level_keys = set(raw_levels.keys())
        if level_keys != _REQUIRED_AUTONOMY_LEVELS:
            raise PolicyValidationError(
                f"autonomy_levels must have exactly {sorted(_REQUIRED_AUTONOMY_LEVELS)}, "
                f"got {sorted(level_keys)}"
            )

        autonomy_levels: dict[str, AutonomyLevelDefinition] = {}
        for name, raw in raw_levels.items():
            if not isinstance(raw, dict):
                raise PolicyValidationError(f"Autonomy level {name!r} must be a mapping")
            for k in raw:
                if k not in _KNOWN_AUTONOMY_LEVEL_FIELDS:
                    raise PolicyValidationError(f"Unknown field in autonomy level {name!r}: {k!r}")

            autonomy_levels[name] = AutonomyLevelDefinition(
                name=name,
                description=raw.get("description", ""),
                shell_access=raw.get("shell_access", "none"),
                network_access=raw.get("network_access", "none"),
                requires_approval_for=tuple(raw.get("requires_approval_for", ())),
            )

        # ── Audit ──
        raw_audit = data["audit"]
        if not isinstance(raw_audit, dict):
            raise PolicyValidationError("audit must be a mapping")
        for k in raw_audit:
            if k not in _KNOWN_AUDIT_FIELDS:
                raise PolicyValidationError(f"Unknown field in audit: {k!r}")
        if not raw_audit.get("enabled"):
            raise PolicyValidationError("audit.enabled must be true")
        if not raw_audit.get("hash_chain"):
            raise PolicyValidationError("audit.hash_chain must be true")
        if not raw_audit.get("redact_credentials"):
            raise PolicyValidationError("audit.redact_credentials must be true")
        if not raw_audit.get("fail_closed_on_persistence_error"):
            raise PolicyValidationError("audit.fail_closed_on_persistence_error must be true")

        # ── Fail-closed ──
        raw_fail = data["fail_closed"]
        if not isinstance(raw_fail, dict):
            raise PolicyValidationError("fail_closed must be a mapping")

        for key in _REQUIRED_FAIL_CLOSED_KEYS:
            if key not in raw_fail:
                raise PolicyValidationError(f"Missing fail_closed key: {key!r}")
            if raw_fail[key] != "deny":
                raise PolicyValidationError(f"fail_closed.{key} must be 'deny', got {raw_fail[key]!r}")

        # Check for unknown fail_closed keys
        for k in raw_fail:
            if k not in _REQUIRED_FAIL_CLOSED_KEYS:
                raise PolicyValidationError(f"Unknown field in fail_closed: {k!r}")

        fail_closed = dict(raw_fail)

        # ── Credentials ──
        raw_creds = data["credentials"]
        if not isinstance(raw_creds, dict):
            raise PolicyValidationError("credentials must be a mapping")
        for k in raw_creds:
            if k not in _KNOWN_CREDENTIAL_FIELDS:
                raise PolicyValidationError(f"Unknown field in credentials: {k!r}")
        if raw_creds.get("agent_access") != "deny":
            raise PolicyValidationError("credentials.agent_access must be 'deny'")

        # ── Budget (optional) ──
        if "budget" in data:
            raw_budget = data["budget"]
            if not isinstance(raw_budget, dict):
                raise PolicyValidationError("budget must be a mapping")
            for k in raw_budget:
                if k not in _KNOWN_BUDGET_FIELDS:
                    raise PolicyValidationError(f"Unknown field in budget: {k!r}")

        return PolicySnapshot(
            schema_version=schema_version,
            policy_version=policy_version,
            actions=MappingProxyType(actions),
            resources=MappingProxyType(resources),
            agents=MappingProxyType(agents),
            autonomy_restrictions=tuple(denials),
            autonomy_levels=MappingProxyType(autonomy_levels),
            fail_closed=MappingProxyType(fail_closed),
        )

    def _parse_capabilities(
        self,
        raw_list: list,
        kind: str,
        agent_name: str,
        action_names: set[str],
    ) -> tuple[CapabilityEntry, ...]:
        """Parse a list of capability entries (allow or deny)."""
        if not isinstance(raw_list, list):
            raise PolicyValidationError(
                f"Agent {agent_name!r}: capabilities.{kind} must be a list"
            )

        entries: list[CapabilityEntry] = []
        for item in raw_list:
            if not isinstance(item, dict):
                raise PolicyValidationError(
                    f"Agent {agent_name!r}: each {kind} entry must be a mapping"
                )
            for k in item:
                if k not in _KNOWN_CAPABILITY_FIELDS:
                    raise PolicyValidationError(
                        f"Unknown field in agent {agent_name!r} {kind}: {k!r}"
                    )

            action = item.get("action", "")
            if not action:
                raise PolicyValidationError(
                    f"Agent {agent_name!r}: {kind} entry missing 'action'"
                )

            # Validate wildcard
            _validate_wildcard(action, action_names)

            values = tuple(item.get("values", ()))
            if not isinstance(values, tuple):
                values = tuple(values)

            entries.append(CapabilityEntry(
                action=action,
                resource=item.get("resource"),
                values=values,
                sandbox_level=item.get("sandbox_level"),
            ))

        return tuple(entries)