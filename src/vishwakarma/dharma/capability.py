"""Task-scoped capability issuance and validation for Dharma.

Capabilities are reusable, scoped authorization tokens issued by
the trusted platform. They are NOT the same as single-use approval
evidence — a capability grants ongoing permission for a task's
lifetime, while approval evidence authorizes one specific operation.

Capabilities are:
- Task-scoped (bound to agent_id + task_id)
- Tamper-resistant (HMAC-signed with a platform secret)
- Non-delegatable by default
- Expiring (with configurable TTL)
- Revocable (by the platform)
- Replay-protected (using operation sequence numbers)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional

from .identity import AgentIdentity, TaskIdentity


@dataclass(frozen=True)
class Capability:
    """A task-scoped capability granting ongoing permission.

    Tamper-resistant: the signature is HMAC-SHA256 of the canonical
    representation of all fields except the signature itself. A
    capability with a mismatched signature is invalid.

    Attributes:
        agent_id: Agent this capability is for.
        task_id: Task this capability is bound to.
        repository_id: Repository this capability is valid in.
        permitted_actions: Frozenset of action names allowed.
        permitted_profiles: Frozenset of LLM profiles allowed.
        permitted_resources: Frozenset of resource names allowed.
        issued_at: When this capability was issued.
        expires_at: When this capability expires.
        nonce: Random nonce for uniqueness.
        max_tokens: Token budget for this task.
        max_cost_microdollars: Cost budget in microdollars.
        non_delegation: If True, this capability cannot be delegated.
        operation_counter: Current operation sequence (for replay protection).
        signature: HMAC-SHA256 of the capability's canonical representation.
    """

    agent_id: str
    task_id: str
    repository_id: str
    permitted_actions: frozenset[str]
    permitted_profiles: frozenset[str]
    permitted_resources: frozenset[str]
    issued_at: str
    expires_at: str
    nonce: str
    max_tokens: int
    max_cost_microdollars: int
    non_delegation: bool = True
    operation_counter: int = 0
    signature: str = ""

    def canonical_payload(self) -> str:
        """Serialize the capability for signature verification.

        Excludes the signature field itself.
        """
        payload = {
            "agent_id": self.agent_id,
            "task_id": self.task_id,
            "repository_id": self.repository_id,
            "permitted_actions": sorted(self.permitted_actions),
            "permitted_profiles": sorted(self.permitted_profiles),
            "permitted_resources": sorted(self.permitted_resources),
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "nonce": self.nonce,
            "max_tokens": self.max_tokens,
            "max_cost_microdollars": self.max_cost_microdollars,
            "non_delegation": self.non_delegation,
            "operation_counter": self.operation_counter,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    def verify_signature(self, secret: bytes) -> bool:
        """Verify the HMAC-SHA256 signature against the platform secret."""
        if not self.signature:
            return False
        expected = hmac.new(
            secret,
            self.canonical_payload().encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, self.signature)

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        if now is None:
            now = datetime.now(timezone.utc)
        try:
            exp = datetime.fromisoformat(self.expires_at)
            return now >= exp
        except (ValueError, TypeError):
            return True

    def is_valid(self, secret: bytes, now: Optional[datetime] = None) -> bool:
        """Capability is valid if:
        - Signature matches
        - Not expired
        - Not revoked (checked by issuer)
        """
        if self.is_expired(now):
            return False
        return self.verify_signature(secret)

    def permits_action(self, action: str) -> bool:
        """Check if this capability permits the given action."""
        return action in self.permitted_actions

    def permits_profile(self, profile: str) -> bool:
        """Check if this capability permits the given LLM profile."""
        return profile in self.permitted_profiles

    def permits_resource(self, resource: str) -> bool:
        """Check if this capability permits the given resource."""
        return resource in self.permitted_resources


class CapabilityIssuer:
    """Issues task-scoped capabilities with HMAC signatures.

    The signing secret is generated at platform startup and never
    exposed to agents. Agents receive capability tokens but cannot
    forge them without the secret.
    """

    def __init__(self, secret: Optional[bytes] = None):
        self._secret = secret or secrets.token_bytes(32)
        self._revoked: set[str] = set()  # Set of revoked task_ids
        self._lock = threading.Lock()
        self._counters: dict[str, int] = {}  # task_id → next operation counter
        self._issued: dict[str, Capability] = {}  # task_id → active capability

    @property
    def secret(self) -> bytes:
        """The signing secret (platform-internal only)."""
        return self._secret

    def issue(
        self,
        agent: AgentIdentity,
        task: TaskIdentity,
        permitted_actions: frozenset[str],
        permitted_profiles: frozenset[str],
        permitted_resources: frozenset[str],
        max_tokens: int = 10000,
        max_cost_microdollars: int = 100,
        ttl_seconds: int = 3600,
    ) -> Capability:
        """Issue a task-scoped capability for an agent+task.

        The capability is signed with the platform secret.
        Non-delegation is enforced by default.
        """
        now = datetime.now(timezone.utc)
        nonce = secrets.token_hex(16)

        cap = Capability(
            agent_id=agent.agent_id,
            task_id=task.task_id,
            repository_id=task.repository_id,
            permitted_actions=permitted_actions,
            permitted_profiles=permitted_profiles,
            permitted_resources=permitted_resources,
            issued_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
            nonce=nonce,
            max_tokens=max_tokens,
            max_cost_microdollars=max_cost_microdollars,
            non_delegation=True,
            operation_counter=0,
        )

        # Sign
        signature = hmac.new(
            self._secret,
            cap.canonical_payload().encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        # Reconstruct with signature (frozen)
        signed_cap = Capability(
            agent_id=cap.agent_id,
            task_id=cap.task_id,
            repository_id=cap.repository_id,
            permitted_actions=cap.permitted_actions,
            permitted_profiles=cap.permitted_profiles,
            permitted_resources=cap.permitted_resources,
            issued_at=cap.issued_at,
            expires_at=cap.expires_at,
            nonce=cap.nonce,
            max_tokens=cap.max_tokens,
            max_cost_microdollars=cap.max_cost_microdollars,
            non_delegation=cap.non_delegation,
            operation_counter=cap.operation_counter,
            signature=signature,
        )

        with self._lock:
            self._issued[task.task_id] = signed_cap
            self._counters[task.task_id] = 0

        return signed_cap

    def validate(self, cap: Capability) -> bool:
        """Validate a capability.

        Checks:
        - Signature matches platform secret
        - Not expired
        - Not revoked
        - Agent/task/repository match the issued capability
        """
        if cap.is_expired():
            return False

        if not cap.verify_signature(self._secret):
            return False

        with self._lock:
            if cap.task_id in self._revoked:
                return False

            # Verify the capability matches what was issued
            issued = self._issued.get(cap.task_id)
            if issued is None:
                return False
            if issued.signature != cap.signature:
                return False

            return True

    def revoke(self, task_id: str) -> bool:
        """Revoke all capabilities for a task."""
        with self._lock:
            self._revoked.add(task_id)
            self._issued.pop(task_id, None)
            self._counters.pop(task_id, None)
        return True

    def next_operation_counter(self, task_id: str) -> int:
        """Get the next operation counter for replay protection.

        Each call increments the counter, ensuring that each
        operation within a task gets a unique sequence number.
        """
        with self._lock:
            if task_id not in self._counters:
                self._counters[task_id] = 0
            counter = self._counters[task_id]
            self._counters[task_id] = counter + 1
            return counter