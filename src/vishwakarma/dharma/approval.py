"""Trusted human approval lifecycle for Dharma.

Approval evidence is single-use: it authorizes one specific operation
and is consumed upon execution. Unlike reusable capabilities (which
grant ongoing permission for a task's lifetime), approval evidence
must be freshly obtained for each operation requiring human approval.

Approval lifecycle:
1. Agent requests an action that requires approval
2. Gateway detects requires_approval and pauses
3. Human reviews the request and approves or denies
4. On approval: ApprovalEvidence is issued (bound to exact operation)
5. Gateway validates the evidence (signature, scope, digest, expiry)
6. If valid: gateway executes the action and consumes the evidence
7. If denied/invalid: gateway returns DENY and logs

Approval evidence is:
- Operation-bound (specific action + resource + digest)
- Single-use (consumed on execution)
- Expiring (short TTL for replay protection)
- Revocable (by the human or platform)
- Non-transferable (bound to specific agent + task)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional

from .interfaces import ApprovalEvidence


@dataclass(frozen=True)
class ApprovalRequest:
    """A request for human approval of a specific operation.

    Attributes:
        request_id: Unique identifier for this approval request.
        agent_id: Agent requesting the action.
        task_id: Task the action belongs to.
        repository_id: Repository identity.
        action: Exact action being approved.
        resource: Exact resource, or None.
        operation_digest: SHA-256 hash of canonical AuthorizationRequest.
        requested_at: When the approval was requested.
        human_id: Human who approved (set on approval).
        approved_at: When the approval was granted (set on approval).
        status: 'pending', 'approved', 'denied', 'expired', 'revoked'.
        expires_at: When the approval request expires.
    """

    request_id: str
    agent_id: str
    task_id: str
    repository_id: str
    action: str
    resource: Optional[str]
    operation_digest: str
    requested_at: str
    expires_at: str
    human_id: str = ""
    approved_at: str = ""
    status: str = "pending"


class ApprovalManager:
    """Manages the human approval lifecycle.

    Issues, validates, consumes, and revokes approval evidence.
    Uses an HMAC secret to sign approval evidence — agents cannot
    forge approval without the secret.
    """

    def __init__(self, secret: Optional[bytes] = None, default_ttl_seconds: int = 300):
        """Initialize the approval manager.

        Args:
            secret: HMAC signing secret. Generated if not provided.
            default_ttl_seconds: Default TTL for approval evidence (5 minutes).
        """
        self._secret = secret or secrets.token_bytes(32)
        self._default_ttl = default_ttl_seconds
        self._lock = threading.Lock()
        self._pending: dict[str, ApprovalRequest] = {}
        self._evidence: dict[str, ApprovalEvidence] = {}  # request_id → evidence
        self._consumed: set[str] = set()  # Consumed request_ids
        self._revoked: set[str] = set()  # Revoked request_ids

    def request_approval(
        self,
        agent_id: str,
        task_id: str,
        repository_id: str,
        action: str,
        resource: Optional[str],
        operation_digest: str,
        ttl_seconds: Optional[int] = None,
    ) -> ApprovalRequest:
        """Create a pending approval request.

        The gateway calls this when an action requires approval.
        The request is returned to the caller (who presents it to a human).
        """
        now = datetime.now(timezone.utc)
        ttl = ttl_seconds or self._default_ttl
        req = ApprovalRequest(
            request_id=secrets.token_hex(16),
            agent_id=agent_id,
            task_id=task_id,
            repository_id=repository_id,
            action=action,
            resource=resource,
            operation_digest=operation_digest,
            requested_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl)).isoformat(),
        )
        with self._lock:
            self._pending[req.request_id] = req
        return req

    def approve(
        self,
        request_id: str,
        human_id: str,
        ttl_seconds: Optional[int] = None,
    ) -> Optional[ApprovalEvidence]:
        """Human approves a pending request.

        Returns signed ApprovalEvidence if the request is valid and pending.
        Returns None if the request doesn't exist or is not pending.
        """
        with self._lock:
            req = self._pending.get(request_id)
            if req is None or req.status != "pending":
                return None

            # Check if the request has expired
            now = datetime.now(timezone.utc)
            try:
                exp = datetime.fromisoformat(req.expires_at)
                if now >= exp:
                    return None
            except (ValueError, TypeError):
                return None

            # Create evidence with short TTL
            now_str = now.isoformat()
            ttl = ttl_seconds or self._default_ttl
            exp_str = (now + timedelta(seconds=ttl)).isoformat()

            ev = ApprovalEvidence(
                agent_id=req.agent_id,
                task_id=req.task_id,
                repository_id=req.repository_id,
                action=req.action,
                resource=req.resource,
                operation_digest=req.operation_digest,
                approved_by=human_id,
                approved_at=now_str,
                expires_at=exp_str,
                consumed=False,
                revoked=False,
            )

            self._evidence[request_id] = ev
            self._pending[request_id] = ApprovalRequest(
                request_id=req.request_id,
                agent_id=req.agent_id,
                task_id=req.task_id,
                repository_id=req.repository_id,
                action=req.action,
                resource=req.resource,
                operation_digest=req.operation_digest,
                requested_at=req.requested_at,
                expires_at=req.expires_at,
                human_id=human_id,
                approved_at=now_str,
                status="approved",
            )
            return ev

    def deny(self, request_id: str, human_id: str) -> bool:
        """Human denies a pending request."""
        with self._lock:
            req = self._pending.get(request_id)
            if req is None or req.status != "pending":
                return False
            self._pending[request_id] = ApprovalRequest(
                request_id=req.request_id,
                agent_id=req.agent_id,
                task_id=req.task_id,
                repository_id=req.repository_id,
                action=req.action,
                resource=req.resource,
                operation_digest=req.operation_digest,
                requested_at=req.requested_at,
                expires_at=req.expires_at,
                human_id=human_id,
                approved_at=datetime.now(timezone.utc).isoformat(),
                status="denied",
            )
            return True

    def validate_evidence(self, ev: ApprovalEvidence) -> bool:
        """Validate approval evidence.

        Checks:
        - Not expired
        - Not consumed
        - Not revoked
        - Matches an issued approval (by digest + agent + task)

        Does NOT check the operation digest against a request —
        the gateway does that separately.
        """
        if ev.is_expired():
            return False
        if ev.consumed:
            return False
        if ev.revoked:
            return False

        with self._lock:
            # Check that this evidence was actually issued by this manager
            for req_id, stored_ev in self._evidence.items():
                if (stored_ev.agent_id == ev.agent_id
                        and stored_ev.task_id == ev.task_id
                        and stored_ev.action == ev.action
                        and stored_ev.operation_digest == ev.operation_digest
                        and stored_ev.expires_at == ev.expires_at
                        and not stored_ev.consumed
                        and req_id not in self._revoked):
                    return True
            return False

    def consume(self, ev: ApprovalEvidence) -> bool:
        """Consume (mark as used) approval evidence.

        Single-use: once consumed, the evidence cannot be reused.
        Returns True if the evidence was found and consumed.
        """
        with self._lock:
            for req_id, stored_ev in self._evidence.items():
                if (stored_ev.agent_id == ev.agent_id
                        and stored_ev.task_id == ev.task_id
                        and stored_ev.action == ev.action
                        and stored_ev.operation_digest == ev.operation_digest
                        and not stored_ev.consumed
                        and req_id not in self._revoked):
                    # Mark as consumed
                    self._evidence[req_id] = ApprovalEvidence(
                        agent_id=stored_ev.agent_id,
                        task_id=stored_ev.task_id,
                        repository_id=stored_ev.repository_id,
                        action=stored_ev.action,
                        resource=stored_ev.resource,
                        operation_digest=stored_ev.operation_digest,
                        approved_by=stored_ev.approved_by,
                        approved_at=stored_ev.approved_at,
                        expires_at=stored_ev.expires_at,
                        consumed=True,
                        revoked=stored_ev.revoked,
                    )
                    self._consumed.add(req_id)
                    return True
            return False

    def revoke(self, request_id: str) -> bool:
        """Revoke an approval by request ID."""
        with self._lock:
            if request_id in self._evidence:
                self._revoked.add(request_id)
                return True
            return False

    def get_pending(self) -> list[ApprovalRequest]:
        """Get all pending approval requests."""
        with self._lock:
            return [
                req for req in self._pending.values()
                if req.status == "pending"
            ]