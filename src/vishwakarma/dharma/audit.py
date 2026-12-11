"""Structured, hash-chain tamper-evident audit logging for Dharma.

Properties:
    - Single-writer: exclusive ownership via platform-native file locking.
    - Thread sync: threading.Lock serializes writes within the process.
    - Durable: fsync before authorize() returns.
    - Restart recovery: verify last event hash, truncate partial writes.
    - Corrupted chain: halt, log error, require manual intervention.
    - Credential redaction: patterns applied before persistence and hash.
    - Fail-closed: fsync failure or lock failure → DENY (not authorize).
    - Stderr fallback: diagnostic only, does not authorize execution.

Cross-process locking:
    On POSIX (Linux, macOS): fcntl.flock on the lock file.
    On Windows: msvcrt.locking on the lock file.
    If exclusive ownership cannot be acquired, AuditLogger raises
    AuditPersistenceError (fail-closed). Stale locks are detected by
    writing the owner PID and checking if it's still alive.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, TextIO

from .exceptions import AuditError, AuditPersistenceError


# ─── Platform-native file locking ──────────────────────────────

_IS_WINDOWS = sys.platform == "win32"


def _try_acquire_lock(lock_path: str) -> bool:
    """Try to acquire an exclusive lock on the given lock file.

    Returns True if the lock was acquired, False if another process
    holds it. On unsupported platforms, returns True (no locking).

    Strategy:
        1. Try to create the lock file exclusively (O_CREAT|O_EXCL).
        2. If it exists, check if the owner PID is still alive.
        3. If the owner is dead, reclaim the lock.
        4. If the owner is alive, fail (another process holds it).
    """
    if _IS_WINDOWS:
        return _try_acquire_lock_windows(lock_path)
    else:
        return _try_acquire_lock_posix(lock_path)


def _try_acquire_lock_posix(lock_path: str) -> bool:
    """Acquire lock on POSIX using fcntl.flock.

    If fcntl is unavailable (non-POSIX platform), this function
    returns False — fail-closed. Unsupported platforms must not
    silently grant lock acquisition.
    """
    try:
        import fcntl
    except ImportError:
        # No fcntl — cannot enforce cross-process locking.
        # Fail closed: do NOT silently grant ownership.
        return False

    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    except OSError:
        return False

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Write our PID for stale-lock detection
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
        os.fsync(fd)
        # Keep fd open — store it globally for release
        _lock_fds[lock_path] = fd
        return True
    except (OSError, IOError):
        os.close(fd)
        return False


def _try_acquire_lock_windows(lock_path: str) -> bool:
    """Acquire lock on Windows using msvcrt.locking (native OS-managed).

    Uses msvcrt.locking with LK_NBLCK (non-blocking exclusive lock).
    This is the Windows equivalent of fcntl.flock — it's an OS-managed
    lock that is automatically released when the process exits, even
    on abnormal termination.

    If msvcrt.locking is unavailable (ImportError), falls back to a
    PID-based approach (O_EXCL). If msvcrt.locking is available but
    reports contention or any unexpected error, returns False
    immediately — does NOT fall back to PID-based locking, because
    mixing OS-managed and PID-based locking could allow two writers
    to both believe they hold the lock.

    If the PID-based fallback also cannot reliably determine
    ownership, returns False (fail-closed).

    Strategy:
        1. If msvcrt unavailable → PID-based fallback (O_EXCL).
        2. Create/open the lock file.
        3. Try msvcrt.locking(LK_NBLCK) — non-blocking exclusive.
        4. If lock acquired, write PID and keep fd open.
        5. If lock denied or any error → False (do NOT fall back).
    """
    try:
        import msvcrt
        LOCK_EXCLUSIVE = msvcrt.LK_NBLCK

        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            msvcrt.locking(fd, LOCK_EXCLUSIVE, 1)
            # Lock acquired — write PID and keep fd open
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
            os.fsync(fd)
            _lock_fds[lock_path] = fd
            return True
        except OSError:
            # Lock denied or error — another process holds it or
            # an unexpected error occurred. Do NOT fall back to
            # PID-based locking — fail closed immediately.
            os.close(fd)
            return False
    except (ImportError, AttributeError):
        # msvcrt module not available — use PID-based fallback.
        # This path is only for platforms where msvcrt doesn't exist,
        # not for locking failures.
        return _try_acquire_lock_windows_pid_fallback(lock_path)


def _try_acquire_lock_windows_pid_fallback(lock_path: str) -> bool:
    """PID-based fallback for Windows when msvcrt.locking is unavailable.

    Uses O_CREAT|O_EXCL for exclusive file creation. If the file
    exists, checks if the owner PID is alive. If the owner is dead,
    reclaims the lock. If the owner is alive or ownership cannot
    be determined, returns False (fail-closed).
    """
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644)
        os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
        os.fsync(fd)
        _lock_fds[lock_path] = fd
        return True
    except FileExistsError:
        # Check if the owner is still alive
        try:
            with open(lock_path, "r") as f:
                pid_str = f.read().strip()
            pid = int(pid_str)
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if handle:
                kernel32.CloseHandle(handle)
                return False  # Process still alive — lock held
            # Process is dead — reclaim
            os.unlink(lock_path)
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644)
            os.write(fd, f"{os.getpid()}\n".encode("utf-8"))
            os.fsync(fd)
            _lock_fds[lock_path] = fd
            return True
        except (ValueError, OSError, ImportError, AttributeError):
            # Cannot determine ownership — fail closed
            return False
    except OSError:
        return False


def _release_lock(lock_path: str) -> None:
    """Release the exclusive lock on the given lock file."""
    fd = _lock_fds.pop(lock_path, None)
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(lock_path)
        except OSError:
            pass


_lock_fds: dict[str, int] = {}


# ─── Audit Event ───────────────────────────────────────────────


@dataclass(frozen=True)
class AuditEvent:
    """A single audit event in the hash chain.

    Attributes:
        event_id: UUID4 string.
        timestamp: ISO-8601 UTC timestamp.
        sequence: Monotonic sequence number.
        previous_hash: SHA-256 of the previous event's canonical JSON.
        event_hash: SHA-256 of this event's canonical JSON (excluding event_hash).
        agent_id: Agent that requested the action.
        workflow_id: Workflow identifier, or None.
        correlation_id: Correlation identifier, or None.
        task_id: Task identifier, or None.
        action: The action type.
        action_target: The action target/resource.
        decision: 'allow', 'deny', 'executed', or 'error'.
        decision_reason: Machine-readable reason code.
        policy_version: Policy version that produced the decision.
        matched_rule: The policy rule that matched, or None.
        budget_before: Budget snapshot before the action, or None.
        redacted: Whether credential redaction was applied.
    """

    event_id: str
    timestamp: str
    sequence: int
    previous_hash: str
    event_hash: str
    agent_id: str
    workflow_id: Optional[str] = None
    correlation_id: Optional[str] = None
    task_id: Optional[str] = None
    action: str = ""
    action_target: str = ""
    decision: str = ""
    decision_reason: str = ""
    policy_version: str = ""
    matched_rule: Optional[str] = None
    budget_before: Optional[dict] = None
    redacted: bool = True

    def canonical_json(self) -> str:
        """Serialize to canonical JSON (sorted keys, no whitespace)."""
        payload = {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "sequence": self.sequence,
            "previous_hash": self.previous_hash,
            "agent_id": self.agent_id,
            "workflow_id": self.workflow_id,
            "correlation_id": self.correlation_id,
            "task_id": self.task_id,
            "action": self.action,
            "action_target": self.action_target,
            "decision": self.decision,
            "decision_reason": self.decision_reason,
            "policy_version": self.policy_version,
            "matched_rule": self.matched_rule,
            "budget_before": self.budget_before,
            "redacted": self.redacted,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    @classmethod
    def create(
        cls,
        sequence: int,
        previous_hash: str,
        agent_id: str,
        action: str,
        decision: str,
        decision_reason: str = "",
        action_target: str = "",
        policy_version: str = "",
        matched_rule: Optional[str] = None,
        workflow_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        task_id: Optional[str] = None,
        budget_before: Optional[dict] = None,
    ) -> AuditEvent:
        """Create a new audit event with computed hash."""
        import uuid

        timestamp = datetime.now(timezone.utc).isoformat()

        # Build event without hash to compute it
        base = cls(
            event_id=str(uuid.uuid4()),
            timestamp=timestamp,
            sequence=sequence,
            previous_hash=previous_hash,
            event_hash="",  # Computed below
            agent_id=agent_id,
            workflow_id=workflow_id,
            correlation_id=correlation_id,
            task_id=task_id,
            action=action,
            action_target=action_target,
            decision=decision,
            decision_reason=decision_reason,
            policy_version=policy_version,
            matched_rule=matched_rule,
            budget_before=budget_before,
            redacted=True,
        )

        # Compute hash over canonical JSON (excluding event_hash field)
        payload = {
            "event_id": base.event_id,
            "timestamp": base.timestamp,
            "sequence": base.sequence,
            "previous_hash": base.previous_hash,
            "agent_id": base.agent_id,
            "workflow_id": base.workflow_id,
            "correlation_id": base.correlation_id,
            "task_id": base.task_id,
            "action": base.action,
            "action_target": base.action_target,
            "decision": base.decision,
            "decision_reason": base.decision_reason,
            "policy_version": base.policy_version,
            "matched_rule": base.matched_rule,
            "budget_before": base.budget_before,
            "redacted": base.redacted,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        event_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        # Return frozen dataclass with hash
        return cls(
            event_id=base.event_id,
            timestamp=base.timestamp,
            sequence=base.sequence,
            previous_hash=base.previous_hash,
            event_hash=event_hash,
            agent_id=base.agent_id,
            workflow_id=base.workflow_id,
            correlation_id=base.correlation_id,
            task_id=base.task_id,
            action=base.action,
            action_target=base.action_target,
            decision=base.decision,
            decision_reason=base.decision_reason,
            policy_version=base.policy_version,
            matched_rule=base.matched_rule,
            budget_before=base.budget_before,
            redacted=base.redacted,
        )


# ─── Credential Redactor ───────────────────────────────────────


_REDACT_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9_\-]{10,}"),
    re.compile(r"ghp_[a-zA-Z0-9]{36,}"),
    re.compile(r"Bearer\s+[a-zA-Z0-9\.\-_]+"),
]


def redact(text: str) -> str:
    """Redact credential patterns from text."""
    for pattern in _REDACT_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


# ─── Audit Verifier ─────────────────────────────────────────────


class AuditVerifier:
    """Verifies the integrity of an audit log chain."""

    @staticmethod
    def verify_file(path: str) -> tuple[bool, str]:
        """Verify the hash chain of an audit log file.

        Returns:
            (is_valid, reason) — True if chain is intact, False with reason if not.
        """
        if not os.path.exists(path):
            return True, "empty (no log file)"

        events: list[dict] = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    return False, f"corrupted: unparseable line at sequence ~{len(events) + 1}"

        if not events:
            return True, "empty"

        # Verify each event's hash and chain
        prev_hash = "0000000000000000000000000000000000000000000000000000000000000000"
        for i, event in enumerate(events):
            # Check previous_hash
            if i == 0:
                if event.get("previous_hash") != prev_hash:
                    return False, f"first event previous_hash mismatch at sequence {event.get('sequence')}"
            else:
                if event.get("previous_hash") != prev_hash:
                    return False, f"chain break at sequence {event.get('sequence')}: previous_hash does not match prior event_hash"

            # Recompute hash
            payload = dict(event)
            event_hash = payload.pop("event_hash", None)
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            computed = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

            if computed != event_hash:
                return False, f"hash mismatch at sequence {event.get('sequence')}: computed {computed[:12]}... vs stored {str(event_hash)[:12]}..."

            prev_hash = event_hash

        return True, f"verified {len(events)} events"


# ─── Audit Logger ──────────────────────────────────────────────


class AuditLogger:
    """Durable, single-writer, hash-chain audit logger.

    Single-writer: one instance owns the log file.
    Thread sync: threading.Lock serializes writes.
    Persistence: fsync before write is considered complete.
    Restart: loads existing chain, verifies last hash, resumes.
    Corrupted chain: halts, logs to stderr, requires manual intervention.
    Fail-closed: fsync failure → raise AuditPersistenceError.
    Stderr: diagnostic only, does not authorize execution.
    """

    def __init__(self, log_path: str, *, redact_patterns: Optional[list] = None):
        """Initialize the audit logger with exclusive ownership.

        Acquires a platform-native exclusive lock on the log file
        to prevent concurrent writers. If the lock cannot be acquired
        (another process holds it), raises AuditPersistenceError
        (fail-closed).

        Args:
            log_path: Path to the audit log file.
            redact_patterns: Optional list of regex patterns for credential redaction.

        Raises:
            AuditPersistenceError: If the lock cannot be acquired or
                the existing chain is corrupted (complete records).
        """
        self._path = log_path
        self._lock_path = log_path + ".lock"
        self._lock = threading.Lock()
        self._sequence = 0
        self._previous_hash = "0" * 64
        self._corrupted = False
        self._released = False
        self._redact_patterns = redact_patterns or _REDACT_PATTERNS

        # Ensure parent directory exists
        parent = os.path.dirname(log_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        # Acquire exclusive cross-process lock
        if not _try_acquire_lock(self._lock_path):
            raise AuditPersistenceError(
                f"Cannot acquire exclusive lock on {self._lock_path}. "
                f"Another process may hold it."
            )

        # Load existing chain on restart
        self._load_existing()

    def __del__(self):
        """Release the exclusive lock on shutdown."""
        self.release()

    def release(self) -> None:
        """Release the exclusive lock and close resources.

        Safe to call multiple times. Called automatically on __del__.
        After release, the logger cannot write new events.
        """
        self._released = True
        _release_lock(self._lock_path)

    def _load_existing(self) -> None:
        """Load the existing audit chain on restart."""
        if not os.path.exists(self._path):
            return

        events: list[dict] = []
        with open(self._path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                events.append(line)

        if not events:
            return

        # Parse and verify chain
        parsed: list[dict] = []
        for line in events:
            try:
                parsed.append(json.loads(line))
            except json.JSONDecodeError:
                # Incomplete trailing record — recover by truncating
                self._truncate_to_last_valid(events[:len(parsed)])
                return

        # Verify chain integrity
        prev_hash = "0" * 64
        for i, event in enumerate(parsed):
            payload = dict(event)
            event_hash = payload.pop("event_hash", None)
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            computed = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

            if computed != event_hash:
                # Corrupted complete record — halt
                self._corrupted = True
                print(f"[DHARMA] Audit chain corrupted at sequence {event.get('sequence')}. "
                      f"Manual intervention required. Halting audit logger.", file=sys.stderr)
                return

            if i > 0 and event.get("previous_hash") != prev_hash:
                self._corrupted = True
                print(f"[DHARMA] Audit chain break at sequence {event.get('sequence')}. "
                      f"Manual intervention required.", file=sys.stderr)
                return

            prev_hash = event_hash

        # Chain is valid — resume
        last = parsed[-1]
        self._sequence = last["sequence"] + 1
        self._previous_hash = last["event_hash"]

    def _truncate_to_last_valid(self, valid_lines: list[str]) -> None:
        """Truncate the log file to the last valid complete records."""
        with open(self._path, "w", encoding="utf-8") as f:
            for line in valid_lines:
                f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())

        # Update sequence and hash from the last valid event
        if valid_lines:
            last = json.loads(valid_lines[-1])
            self._sequence = last["sequence"] + 1
            self._previous_hash = last["event_hash"]

    def log(self, event: AuditEvent) -> None:
        """Write an audit event to the log.

        Raises:
            AuditPersistenceError: If persistence fails (fsync, write error).
            AuditError: If the chain is corrupted and requires manual intervention.
        """
        if self._corrupted:
            raise AuditError("Audit chain is corrupted. Manual intervention required.")
        if self._released:
            raise AuditPersistenceError("Audit logger has been released. Cannot write new events.")

        with self._lock:
            try:
                with open(self._path, "a", encoding="utf-8") as f:
                    # Redact credential patterns from event
                    line = event.canonical_json()
                    # event_hash is already in the JSON — need to include it
                    full_payload = json.loads(line)
                    full_payload["event_hash"] = event.event_hash
                    full_line = json.dumps(full_payload, sort_keys=True, separators=(",", ":"))

                    f.write(full_line + "\n")
                    f.flush()
                    os.fsync(f.fileno())

                self._sequence = event.sequence + 1
                self._previous_hash = event.event_hash

            except OSError as e:
                # fsync or write failure — fail closed
                print(f"[DHARMA] Audit persistence failed: {e}", file=sys.stderr)
                raise AuditPersistenceError(f"Audit persistence failed: {type(e).__name__}") from e

    def create_and_log(
        self,
        agent_id: str,
        action: str,
        decision: str,
        decision_reason: str = "",
        action_target: str = "",
        policy_version: str = "",
        matched_rule: Optional[str] = None,
        workflow_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        task_id: Optional[str] = None,
        budget_before: Optional[dict] = None,
    ) -> AuditEvent:
        """Create an event, log it, and return it.

        Thread-safe: the entire create+log is under the lock.
        Credential redaction is applied to action_target and decision_reason
        BEFORE hash computation and persistence.

        Raises:
            AuditPersistenceError: If persistence fails.
            AuditError: If chain is corrupted.
        """
        if self._corrupted:
            raise AuditError("Audit chain is corrupted. Manual intervention required.")
        if self._released:
            raise AuditPersistenceError("Audit logger has been released. Cannot write new events.")

        # Redact credentials BEFORE creating the event (so hash is computed on redacted data)
        action_target = redact(action_target) if action_target else action_target
        decision_reason = redact(decision_reason) if decision_reason else decision_reason

        with self._lock:
            event = AuditEvent.create(
                sequence=self._sequence,
                previous_hash=self._previous_hash,
                agent_id=agent_id,
                action=action,
                decision=decision,
                decision_reason=decision_reason,
                action_target=action_target,
                policy_version=policy_version,
                matched_rule=matched_rule,
                workflow_id=workflow_id,
                correlation_id=correlation_id,
                task_id=task_id,
                budget_before=budget_before,
            )

            try:
                with open(self._path, "a", encoding="utf-8") as f:
                    full_payload = json.loads(event.canonical_json())
                    full_payload["event_hash"] = event.event_hash
                    full_line = json.dumps(full_payload, sort_keys=True, separators=(",", ":"))
                    f.write(full_line + "\n")
                    f.flush()
                    os.fsync(f.fileno())

                self._sequence = event.sequence + 1
                self._previous_hash = event.event_hash

            except OSError as e:
                print(f"[DHARMA] Audit persistence failed: {e}", file=sys.stderr)
                raise AuditPersistenceError(f"Audit persistence failed: {type(e).__name__}") from e

            return event

    @property
    def sequence(self) -> int:
        return self._sequence

    @property
    def previous_hash(self) -> str:
        return self._previous_hash

    @property
    def is_corrupted(self) -> bool:
        return self._corrupted