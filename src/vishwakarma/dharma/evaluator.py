"""Deterministic policy evaluator for Dharma.

Implements the 12-step evaluation algorithm from §16.14 of the
M4.0 architecture document. Side-effect-free — audit, budget,
and approval consumption belong to the enforcement gateway.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .interfaces import (
    AuthorizationDecision,
    AuthorizationRequest,
    PolicyContext,
    PolicyEvaluator,
)
from .exceptions import AuthorizationDenial
from .models import (
    AgentDefinition,
    CapabilityEntry,
    PolicySnapshot,
)


def _deny(reason_code: str, detail: str = "") -> AuthorizationDenial:
    """Create an AuthorizationDenial (control-flow signal, not an exception)."""
    return AuthorizationDenial(reason_code=reason_code, detail=detail)


class DharmaEvaluator:
    """Deterministic native Python policy evaluator.

    Implements the 12-step evaluation algorithm:
    1. Valid policy snapshot and request
    2. Trusted identity and task context
    3. Registered action and required attributes
    4. Organization and platform invariants (global denials)
    5. Canonical resource resolution
    6. All applicable explicit denials (deny precedence)
    7. Agent and repository permissions (allow check)
    8. Task capability intersection
    9. Effective autonomy restrictions
    10. Budget and resource constraints
    11. Required trusted approval evidence
    12. Deterministic authorization decision

    The evaluator is side-effect-free. It never writes audit,
    never reserves budget, never consumes approval. Those belong
    to the enforcement gateway.
    """

    def __init__(self, policy: PolicySnapshot):
        """Initialize with a validated, immutable policy snapshot."""
        self._policy = policy

    @property
    def policy(self) -> PolicySnapshot:
        """The immutable policy snapshot (read-only access)."""
        return self._policy

    def evaluate(
        self, request: AuthorizationRequest, context: PolicyContext
    ) -> AuthorizationDecision:
        """Evaluate an authorization request deterministically.

        Never raises. All errors return DENY.
        """
        try:
            self._evaluate_steps(request, context)
        except AuthorizationDenial as denial:
            return AuthorizationDecision.deny(
                reason_code=denial.reason_code,
                detail=denial.detail,
                policy_version=self._policy.policy_version,
            )
        except Exception:
            # Fail-closed: any unexpected error → DENY
            return AuthorizationDecision.deny(
                reason_code="evaluation_error",
                detail="",
                policy_version=self._policy.policy_version,
            )

        return AuthorizationDecision.allow(
            matched_rule=self._matched_rule or "default",
            policy_version=self._policy.policy_version,
        )

    _matched_rule: Optional[str] = None

    def _evaluate_steps(
        self, request: AuthorizationRequest, context: PolicyContext
    ) -> None:
        """Run the 12-step evaluation. Raises AuthorizationDenial on deny."""
        self._matched_rule: Optional[str] = None

        # Step 1: Valid policy snapshot and request
        if not self._policy.is_loaded:
            raise _deny("policy_not_loaded")
        if request is None:
            raise _deny("malformed_request")
        if not request.is_well_formed():
            raise _deny("malformed_request")

        # Step 2: Trusted identity and task context
        if not context.has_repository_identity():
            raise _deny("missing_repository_context")
        if not context.has_task_context():
            raise _deny("missing_task_context")
        if not request.agent_id:
            raise _deny("missing_agent_id")

        # Step 3: Registered action and required attributes
        if request.action not in self._policy.actions:
            raise _deny("unknown_action", request.action)

        action_def = self._policy.actions[request.action]
        if request.action.startswith("sandbox."):
            if (request.task_id != context.task_id or not context.workspace_root
                    or request.resource_path != context.workspace_root
                    or request.resource != "worktree"
                    or request.agent_id != context.sandbox_agent
                    or request.action not in context.sandbox_actions
                    or request.sandbox_id != context.sandbox_id
                    or (request.action == "sandbox.create") != (request.sandbox_id is None)
                    or (request.action != "sandbox.create" and not request.sandbox_id)
                    or (request.action == "sandbox.destroy") != (request.agent_id == "control_plane")):
                raise _deny("sandbox_binding_mismatch")
            if request.action == "sandbox.execute" and not request.command:
                raise _deny("missing_command")
            if request.action == "sandbox.apply" and (not request.correlation_id or not request.ref):
                raise _deny("missing_artifact_digest")

        # Check agents_allowed (empty = no agents permitted)
        if action_def.is_prohibited:
            raise _deny("action_not_permitted_for_agents")

        # Check required fields
        # Map action 'requires' field names to request attributes
        field_map = {"path": "resource_path"}
        for field_name in action_def.requires:
            attr = field_map.get(field_name, field_name)
            if not getattr(request, attr, None) and attr not in request.extra:
                raise _deny(f"missing_required_field:{field_name}")

        # Step 4: Organization and platform invariants (global denials)
        for denial in self._policy.autonomy_restrictions:
            if self._matches_wildcard(request.action, denial.action):
                if denial.resource is None or self._resource_matches(request, denial.resource):
                    raise _deny("platform_invariant", denial.reason)

        # Step 5: Canonical resource resolution
        if action_def.requires_resource:
            if not request.resource and not request.resource_path:
                raise _deny("missing_resource_context")

        if request.resource_path and context.workspace_root:
            resolved = self._canonical_resolve(request.resource_path, context.workspace_root)
            if not self._is_within_workspace(resolved, context.workspace_root):
                raise _deny("resource_outside_workspace")

        # Step 6: All applicable explicit denials (deny precedence)
        agent = self._policy.agents.get(request.agent_id)
        if agent is None:
            raise _deny("unknown_agent")

        for deny_entry in agent.deny:
            if self._matches_wildcard(request.action, deny_entry.action):
                if deny_entry.resource is None or self._resource_matches(request, deny_entry.resource):
                    # Check values constraint if present
                    if deny_entry.values and request.profile and request.profile not in deny_entry.values:
                        continue  # This deny rule's value constraint doesn't match
                    raise _deny("explicit_deny", f"{deny_entry.action} on {deny_entry.resource or 'any'}")

        # Step 7: Agent and repository permissions (allow check)
        allowed = False
        matched_rule = None
        for allow_entry in agent.allow:
            if self._matches_wildcard(request.action, allow_entry.action):
                if allow_entry.resource is None or self._resource_matches(request, allow_entry.resource):
                    # Check values constraint
                    if allow_entry.values and request.profile and request.profile not in allow_entry.values:
                        continue
                    # Check sandbox level constraint
                    if allow_entry.sandbox_level and not request.extra.get("sandbox_level"):
                        continue
                    allowed = True
                    matched_rule = f"{allow_entry.action} on {allow_entry.resource or 'any'}"
                    break

        if not allowed:
            raise _deny("no_matching_allow_rule")

        self._matched_rule = matched_rule

        # Step 8: Task capability intersection
        # (M4.1: no task capability implementation — pass through)

        # Step 9: Effective autonomy restrictions
        effective_level = agent.autonomy_level
        if context.repo_max_autonomy is not None:
            effective_level = min(effective_level, context.repo_max_autonomy)

        level_name = f"L{effective_level}_{'confined' if effective_level == 0 else 'supervised' if effective_level == 1 else 'autonomous' if effective_level == 2 else 'trusted'}"
        level_def = self._policy.autonomy_levels.get(level_name)
        if level_def is not None:
            if not level_def.permits(request.action):
                raise _deny("autonomy_level_exceeded", f"L{effective_level}")

        # Step 10: Budget and resource constraints
        # (M4.1: interface only — no runtime budget enforcement)

        # Step 11: Required trusted approval evidence
        # NOTE: The evaluator does NOT check approval evidence.
        # Approval validation is the gateway's responsibility
        # (enforcement point, not decision point). The evaluator
        # only checks policy allow/deny rules. The gateway enforces
        # mandatory prerequisites after the evaluator returns ALLOW.
        # This keeps the evaluator side-effect-free and delegates
        # trusted validation to the enforcement layer.

        # Step 12: Deterministic authorization decision — ALLOW
        # (Control flow reaches here → allow)

    # ─── Matching helpers ───────────────────────────────────────

    def _matches_wildcard(self, action: str, pattern: str) -> bool:
        """Check if a wildcard action pattern matches the given action."""
        if pattern == action:
            return True
        if "*" not in pattern:
            return False
        parts = pattern.split("*")
        if len(parts) == 2:
            prefix, suffix = parts
            return action.startswith(prefix) and action.endswith(suffix) and len(action) >= len(prefix) + len(suffix)
        return False

    def _resource_matches(self, request: AuthorizationRequest, resource_name: str) -> bool:
        """Check if the request's resource matches the given resource name."""
        if request.resource == resource_name:
            return True
        # For git_ref resources, check ref against values
        if resource_name in self._policy.resources:
            res = self._policy.resources[resource_name]
            if res.type == "git_ref" and request.ref:
                for v in res.values:
                    if v.endswith("/**"):
                        prefix = v[:-3]
                        if request.ref.startswith(prefix):
                            return True
                    elif request.ref == v:
                        return True
            return False
        return False

    def _canonical_resolve(self, path: str, workspace_root: str) -> Path:
        """Resolve a filesystem path to its canonical form.

        Handles:
        - Relative paths → absolute
        - Symlinks → real targets
        - Parent traversal (..) → resolved
        - Case normalization (Windows)
        """
        p = Path(path)
        if not p.is_absolute():
            p = Path(workspace_root) / p

        # pathlib.Path.resolve() handles symlinks, .., and case
        try:
            return p.resolve()
        except (OSError, RuntimeError):
            # If resolve fails (e.g., broken symlink), use absolute
            return p.absolute()

    def _is_within_workspace(self, resolved: Path, workspace_root: Path | str) -> bool:
        """Check if a resolved path is within the workspace root."""
        try:
            root = Path(workspace_root).resolve()
            resolved.relative_to(root)
            return True
        except ValueError:
            return False
        except (OSError, RuntimeError):
            return False
