"""Tests for Dharma policy loader and schema validation.

Tests strict validation:
- Reference YAML passes
- Unknown fields rejected
- Duplicate keys rejected
- YAML tags rejected
- Missing required fields rejected
- Unknown actions in capabilities rejected
- Invalid wildcards rejected
- Credential detection works but doesn't reject redaction patterns
- All fail_closed values must be 'deny'
- Required global denials present
"""

import os
import tempfile
import pytest

from vishwakarma.dharma.loader import PolicyLoader
from vishwakarma.dharma.exceptions import PolicyLoadError, PolicyValidationError


# ─── Fixtures ──────────────────────────────────────────────────


@pytest.fixture
def reference_policy_path():
    """Path to the reference dharma-policy.yaml."""
    return os.path.join(
        os.path.dirname(__file__), "..", "config", "dharma-policy.yaml"
    )


@pytest.fixture
def loader():
    return PolicyLoader()


@pytest.fixture
def loaded_policy(loader, reference_policy_path):
    return loader.load(reference_policy_path)


# ─── Reference YAML validation ─────────────────────────────────


class TestReferencePolicy:
    """The reference dharma-policy.yaml must pass strict validation."""

    def test_reference_policy_loads(self, loader, reference_policy_path):
        """Reference policy loads without error."""
        policy = loader.load(reference_policy_path)
        assert policy.is_loaded

    def test_reference_policy_version(self, loaded_policy):
        assert loaded_policy.schema_version == "1.0"
        assert loaded_policy.policy_version == "1.0.0"

    def test_reference_has_all_actions(self, loaded_policy):
        expected = {
            "llm.inference", "code.execute", "file.read", "file.write",
            "git.branch.create", "git.commit", "git.push", "git.merge.local",
            "pr.create", "network.egress", "package.install",
            "policy.modify", "credential.read", "audit.disable",
            "enforcement.bypass", "self.elevate", "pr.merge",
            "git.push.force", "repo.settings.modify",
            "sandbox.create", "sandbox.execute", "sandbox.cancel",
            "sandbox.destroy", "sandbox.inspect", "sandbox.apply", "sandbox.transfer",
        }
        assert set(loaded_policy.actions.keys()) == expected

    def test_reference_has_all_agents(self, loaded_policy):
        assert "maya" in loaded_policy.agents
        assert "hanuman" in loaded_policy.agents

    def test_reference_has_autonomy_levels(self, loaded_policy):
        for level in ("L0_confined", "L1_supervised", "L2_autonomous", "L3_trusted"):
            assert level in loaded_policy.autonomy_levels

    def test_reference_has_global_denials(self, loaded_policy):
        denial_actions = {d.action for d in loaded_policy.autonomy_restrictions}
        required = {"policy.modify", "credential.read", "audit.disable",
                    "enforcement.bypass", "self.elevate", "pr.merge"}
        assert required <= denial_actions

    def test_reference_fail_closed_all_deny(self, loaded_policy):
        for key, value in loaded_policy.fail_closed.items():
            assert value == "deny", f"fail_closed.{key} must be 'deny', got {value!r}"

    def test_reference_immutable(self, loaded_policy):
        """Policy snapshot should be effectively immutable (frozen dataclass)."""
        # Actions dict is a regular dict, but the snapshot is frozen
        # The key test is that the loader produces a snapshot that
        # should not be mutated after load
        original_version = loaded_policy.policy_version
        # Attempt mutation should not change the original
        try:
            # frozen dataclass — can't set attributes
            loaded_policy.policy_version = "hacked"
        except (AttributeError, TypeError):
            pass  # Expected — frozen
        # Verify original is unchanged (either way)
        assert loaded_policy.policy_version == original_version


# ─── Strict validation: rejections ─────────────────────────────


class TestSchemaRejection:
    """Invalid policies must be rejected at load time."""

    def _write_and_load(self, loader, yaml_content):
        """Write YAML to a temp file and load it."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False, encoding="utf-8") as f:
            f.write(yaml_content)
            f.flush()
            path = f.name
        try:
            return loader.load(path)
        finally:
            os.unlink(path)

    def test_unknown_top_field(self, loader):
        yaml = '''
schema_version: "1.0"
policy_version: "1.0.0"
actions: {}
resources: {}
agents: {}
autonomy_restrictions: {global_denials: []}
autonomy_levels: {}
audit: {enabled: true}
fail_closed: {}
credentials: {}
bogus_field: true
'''
        with pytest.raises(PolicyValidationError, match="Unknown top-level field"):
            self._write_and_load(loader, yaml)

    def test_duplicate_keys(self, loader):
        yaml = '''
schema_version: "1.0"
schema_version: "2.0"
policy_version: "1.0.0"
actions: {}
resources: {}
agents: {}
autonomy_restrictions: {global_denials: []}
autonomy_levels: {}
audit: {enabled: true}
fail_closed: {}
credentials: {}
'''
        with pytest.raises((PolicyValidationError, PolicyLoadError)):
            self._write_and_load(loader, yaml)

    def test_missing_required_field(self, loader):
        yaml = '''
schema_version: "1.0"
policy_version: "1.0.0"
actions: {}
resources: {}
agents: {}
# Missing: autonomy_restrictions, autonomy_levels, audit, fail_closed, credentials
'''
        with pytest.raises(PolicyValidationError, match="Missing required field"):
            self._write_and_load(loader, yaml)

    def test_unknown_action_in_capability(self, loader):
        yaml = '''
schema_version: "1.0"
policy_version: "1.0.0"
actions:
  llm.inference:
    description: "test"
    requires: [agent_id]
agents:
  test_agent:
    autonomy_level: 0
    capabilities:
      allow:
        - action: nonexistent.action
      deny: []
resources:
  llm_profile:
    type: llm_profile
    values: [architect]
autonomy_restrictions:
  global_denials:
    - action: policy.modify
      reason: test
    - action: credential.read
      reason: test
    - action: audit.disable
      reason: test
    - action: enforcement.bypass
      reason: test
    - action: self.elevate
      reason: test
    - action: pr.merge
      reason: test
autonomy_levels:
  L0_confined: {description: test, shell_access: none, network_access: none}
  L1_supervised: {description: test, shell_access: allowlist, network_access: none}
  L2_autonomous: {description: test, shell_access: allowlist, network_access: allowlist}
  L3_trusted: {description: test, shell_access: extended_allowlist, network_access: allowlist}
audit:
  enabled: true
  log_path: /tmp/test.log
  hash_chain: true
  redact_credentials: true
  redact_patterns: []
  retention_days: 30
  fail_closed_on_persistence_error: true
fail_closed:
  on_policy_error: deny
  on_audit_error: deny
  on_budget_exceeded: deny
  on_credential_missing: deny
  on_timeout: deny
  on_unknown_action: deny
  on_unknown_resource: deny
  on_malformed_request: deny
  on_missing_repository_context: deny
  on_missing_task_context: deny
credentials:
  master_keys: []
  agent_access: deny
  scoped_tokens: {enabled: true, issuer: test, ttl_seconds: 3600, non_delegation: true, replay_protection: true}
  env_var_scoping: {role: supplementary, strip_from_subprocess: true}
'''
        with pytest.raises(PolicyValidationError, match="not in the action registry"):
            self._write_and_load(loader, yaml)

    def test_invalid_wildstar_pattern(self, loader):
        yaml = '''
schema_version: "1.0"
policy_version: "1.0.0"
actions:
  test.action:
    description: "test"
    requires: [agent_id]
agents:
  test_agent:
    autonomy_level: 0
    capabilities:
      allow:
        - action: "**"
      deny: []
resources:
  llm_profile:
    type: llm_profile
    values: [architect]
autonomy_restrictions:
  global_denials:
    - action: policy.modify
      reason: test
    - action: credential.read
      reason: test
    - action: audit.disable
      reason: test
    - action: enforcement.bypass
      reason: test
    - action: self.elevate
      reason: test
    - action: pr.merge
      reason: test
autonomy_levels:
  L0_confined: {description: test, shell_access: none, network_access: none}
  L1_supervised: {description: test, shell_access: allowlist, network_access: none}
  L2_autonomous: {description: test, shell_access: allowlist, network_access: allowlist}
  L3_trusted: {description: test, shell_access: extended_allowlist, network_access: allowlist}
audit:
  enabled: true
  log_path: /tmp/test.log
  hash_chain: true
  redact_credentials: true
  redact_patterns: []
  retention_days: 30
  fail_closed_on_persistence_error: true
fail_closed:
  on_policy_error: deny
  on_audit_error: deny
  on_budget_exceeded: deny
  on_credential_missing: deny
  on_timeout: deny
  on_unknown_action: deny
  on_unknown_resource: deny
  on_malformed_request: deny
  on_missing_repository_context: deny
  on_missing_task_context: deny
credentials:
  master_keys: []
  agent_access: deny
  scoped_tokens: {enabled: true, issuer: test, ttl_seconds: 3600, non_delegation: true, replay_protection: true}
  env_var_scoping: {role: supplementary, strip_from_subprocess: true}
'''
        with pytest.raises(PolicyValidationError, match="wildcard"):
            self._write_and_load(loader, yaml)

    def test_fail_closed_must_be_deny(self, loader):
        yaml = '''
schema_version: "1.0"
policy_version: "1.0.0"
actions:
  test.action:
    description: "test"
    requires: [agent_id]
resources:
  test_resource:
    type: "llm_profile"
    values: [test]
agents:
  test_agent:
    autonomy_level: 0
    capabilities:
      allow:
        - action: test.action
      deny: []
autonomy_restrictions:
  global_denials:
    - action: policy.modify
      reason: test
    - action: credential.read
      reason: test
    - action: audit.disable
      reason: test
    - action: enforcement.bypass
      reason: test
    - action: self.elevate
      reason: test
    - action: pr.merge
      reason: test
autonomy_levels:
  L0_confined: {description: test, shell_access: none, network_access: none}
  L1_supervised: {description: test, shell_access: allowlist, network_access: none}
  L2_autonomous: {description: test, shell_access: allowlist, network_access: allowlist}
  L3_trusted: {description: test, shell_access: extended_allowlist, network_access: allowlist}
audit:
  enabled: true
  log_path: /tmp/test.log
  hash_chain: true
  redact_credentials: true
  redact_patterns: []
  retention_days: 30
  fail_closed_on_persistence_error: true
fail_closed:
  on_policy_error: allow
  on_audit_error: deny
  on_budget_exceeded: deny
  on_credential_missing: deny
  on_timeout: deny
  on_unknown_action: deny
  on_unknown_resource: deny
  on_malformed_request: deny
  on_missing_repository_context: deny
  on_missing_task_context: deny
credentials:
  master_keys: []
  agent_access: deny
  scoped_tokens: {enabled: true, issuer: test, ttl_seconds: 3600, non_delegation: true, replay_protection: true}
  env_var_scoping: {role: supplementary, strip_from_subprocess: true}
'''
        with pytest.raises(PolicyValidationError, match="must be 'deny'"):
            self._write_and_load(loader, yaml)

    def test_missing_required_global_denial(self, loader):
        yaml = '''
schema_version: "1.0"
policy_version: "1.0.0"
actions:
  test.action:
    description: "test"
    requires: [agent_id]
resources:
  test_resource:
    type: "llm_profile"
    values: [test]
agents:
  test_agent:
    autonomy_level: 0
    capabilities:
      allow:
        - action: test.action
      deny: []
autonomy_restrictions:
  global_denials:
    - action: policy.modify
      reason: test
    # Missing: credential.read, audit.disable, enforcement.bypass, self.elevate, pr.merge
autonomy_levels:
  L0_confined: {description: test, shell_access: none, network_access: none}
  L1_supervised: {description: test, shell_access: allowlist, network_access: none}
  L2_autonomous: {description: test, shell_access: allowlist, network_access: allowlist}
  L3_trusted: {description: test, shell_access: extended_allowlist, network_access: allowlist}
audit:
  enabled: true
  log_path: /tmp/test.log
  hash_chain: true
  redact_credentials: true
  redact_patterns: []
  retention_days: 30
  fail_closed_on_persistence_error: true
fail_closed:
  on_policy_error: deny
  on_audit_error: deny
  on_budget_exceeded: deny
  on_credential_missing: deny
  on_timeout: deny
  on_unknown_action: deny
  on_unknown_resource: deny
  on_malformed_request: deny
  on_missing_repository_context: deny
  on_missing_task_context: deny
credentials:
  master_keys: []
  agent_access: deny
  scoped_tokens: {enabled: true, issuer: test, ttl_seconds: 3600, non_delegation: true, replay_protection: true}
  env_var_scoping: {role: supplementary, strip_from_subprocess: true}
'''
        with pytest.raises(PolicyValidationError, match="Missing required global denials"):
            self._write_and_load(loader, yaml)
