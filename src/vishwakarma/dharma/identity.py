"""Trusted identity for Dharma agents and tasks.

Agent identities are NOT supplied by agents — they are established
by the trusted platform. An agent cannot forge or modify its identity.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional


@dataclass(frozen=True)
class AgentIdentity:
    """Trusted agent identity.

    Established by the platform — never by the agent itself.
    Agents cannot create, modify, or forge identities.

    Attributes:
        agent_id: Unique agent identifier (e.g., 'maya', 'hanuman').
        display_name: Human-readable name.
        autonomy_level: Maximum permitted autonomy level (0-3).
        credentials: Frozenset of credential names this agent may access.
    """

    agent_id: str
    display_name: str = ""
    autonomy_level: int = 0
    permitted_credentials: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class TaskIdentity:
    """Trusted task identity.

    Established by the platform (e.g., WorktreeManager) when a task
    is created. Agents cannot create or modify task identities.

    Attributes:
        task_id: Unique task identifier.
        agent_id: Agent assigned to this task.
        workflow_id: Optional workflow identifier.
        repository_id: Repository this task operates in.
        workspace_root: Trusted workspace root path.
        created_at: When the task was created.
        expires_at: When the task expires (for capability TTL).
    """

    task_id: str
    agent_id: str
    workflow_id: Optional[str] = None
    repository_id: str = ""
    workspace_root: str = ""
    created_at: str = ""
    expires_at: str = ""

    @classmethod
    def create(
        cls,
        agent_id: str,
        repository_id: str,
        workspace_root: str,
        workflow_id: Optional[str] = None,
        ttl_seconds: int = 3600,
    ) -> TaskIdentity:
        """Create a new trusted task identity with a random ID."""
        now = datetime.now(timezone.utc)
        return cls(
            task_id=secrets.token_hex(16),
            agent_id=agent_id,
            workflow_id=workflow_id,
            repository_id=repository_id,
            workspace_root=workspace_root,
            created_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
        )


@dataclass(frozen=True)
class RepositoryIdentity:
    """Trusted repository identity.

    Established by the platform — not by agents.

    Attributes:
        repository_id: Unique repository identifier (e.g., 'AM-Analytica/Vishwakarma').
        url: Repository URL.
        max_autonomy: Maximum autonomy level permitted by this repository.
    """

    repository_id: str
    url: str = ""
    max_autonomy: int = 3


class IdentityRegistry:
    """Registry of trusted agent identities.

    Identities are registered at platform startup and cannot be
    modified at runtime by agents. The registry is the sole source
    of trusted identity — agents cannot self-register.
    """

    def __init__(self):
        self._agents: dict[str, AgentIdentity] = {}
        self._tasks: dict[str, TaskIdentity] = {}
        self._repositories: dict[str, RepositoryIdentity] = {}
        self._lock = __import__("threading").Lock()

    def register_agent(self, identity: AgentIdentity) -> None:
        """Register an agent identity. Cannot be called by agents."""
        with self._lock:
            if identity.agent_id in self._agents:
                raise ValueError(f"Agent {identity.agent_id} already registered")
            self._agents[identity.agent_id] = identity

    def register_repository(self, identity: RepositoryIdentity) -> None:
        """Register a repository identity. Cannot be called by agents."""
        with self._lock:
            self._repositories[identity.repository_id] = identity

    def create_task(self, agent_id: str, repository_id: str, workspace_root: str,
                     workflow_id: Optional[str] = None, ttl_seconds: int = 3600) -> TaskIdentity:
        """Create and register a new task identity."""
        if agent_id not in self._agents:
            raise ValueError(f"Agent {agent_id} not registered")
        task = TaskIdentity.create(
            agent_id=agent_id,
            repository_id=repository_id,
            workspace_root=workspace_root,
            workflow_id=workflow_id,
            ttl_seconds=ttl_seconds,
        )
        with self._lock:
            self._tasks[task.task_id] = task
        return task

    def get_agent(self, agent_id: str) -> Optional[AgentIdentity]:
        return self._agents.get(agent_id)

    def get_task(self, task_id: str) -> Optional[TaskIdentity]:
        return self._tasks.get(task_id)

    def get_repository(self, repository_id: str) -> Optional[RepositoryIdentity]:
        return self._repositories.get(repository_id)

    def revoke_task(self, task_id: str) -> bool:
        """Revoke a task identity. Capabilities bound to it become invalid."""
        with self._lock:
            if task_id in self._tasks:
                del self._tasks[task_id]
                return True
            return False