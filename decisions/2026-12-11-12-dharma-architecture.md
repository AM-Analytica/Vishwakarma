# Decision 12 — Dharma: Deterministic Governance Control Plane

**Date:** 2026-12-11
**Status:** Proposed (awaiting approval)
**Playbook:** AI Engineering Playbook v1.0.0 (commit `5cec6f1`)

## Decision

Implement Dharma as a native Python, in-process, deterministic policy
enforcement engine with structured audit logging, credential scoping,
and human approval workflows.

## Rationale

Vishwakarma currently has no runtime security enforcement. WorktreeManager
provides workspace separation but explicitly not security isolation. Triveni
centralizes credentials but does not scope them per-agent. AGENTS.md rules
are convention-only with no technical enforcement.

Before Hanuman (LLM-powered coding agent) is permitted to execute arbitrary
code, a deterministic governance control plane must exist to:

1. Evaluate authorization decisions at execution boundaries
2. Enforce least-privilege per agent and per task
3. Prevent unauthorized access to upstream provider credentials
4. Record structured, tamper-evident audit trails
5. Support human approval for high-risk operations
6. Fail closed on any error, ambiguity, or timeout

## Design

Dharma is:
- A **deterministic** policy engine — same input always produces same decision
- **In-process** — runs within the Vishwakarma Python process, no external services
- **Default-deny** — if policy cannot be evaluated, the operation is denied
- **Fail-closed** — on any error, ambiguity, or timeout, deny
- **Immutable at runtime** — policy is loaded at initialization and cannot be modified by agents
- **Auditable** — every decision is logged with hash-chain tamper evidence
- **Local-first** — no infrastructure beyond the Python process itself

Dharma is NOT:
- An LLM-powered agent (Architecture Principle 2)
- A separate service or microservice (Architecture Principle 9)
- A replacement for Triveni, WorktreeManager, or Brahma
- A web framework, API server, or HTTP endpoint

## Technology Selection

**Native Python policy evaluation** was selected over OPA/Rego and Cedar
because:
- Local-first deployment requires zero external infrastructure
- No Go runtime (OPA), AWS coupling (Cedar), or external DSL required
- In-process Python is directly testable with pytest (Architecture Principle 4)
- Aligns with "no unnecessary infrastructure" (Architecture Principle 9)

Trade-off: we give up formal verification and the ecosystem of OPA/Rego.
This is justified for a single-user developer tool. If Vishwakarma scales
to multi-tenant or server deployment, a more formal policy engine may
be warranted and this ADR should be revisited.

## Implementation Milestones

### M4.1 — Dharma Core and Foundational Audit Logging
Policy engine, audit log (hash-chain), gateway interface, fail-closed
error handling, policy schema (YAML).

### M4.2 — Agent and Tool Authorization
Agent identity, capability tokens, credential scoper (task-scoped
credentials), tool allowlist/denylist, human approval queue.

### M4.3 — Secure Execution Isolation
Resource governor (CPU/memory/time), subprocess sandbox (env stripping,
CWD restriction), worktree hardening (git hook stripping), isolation
strategy documentation (Windows/WSL2/Docker trade-offs).

## What Is NOT Included

- No LLM-based policy decisions (Architecture Principle 5)
- No HTTP server or Docker dependency (Architecture Principle 9)
- No external policy engine (OPA, Cedar, Oso)
- No multi-user authentication (local-first, single OS user)
- No cryptographic signing of audit logs (hash-chain only; future)
- No replacement for Triveni, WorktreeManager, or Brahma

## Security Considerations

- Dharma policy is immutable at runtime — agents cannot modify policies
- Agents cannot read master credentials — Dharma Credential Scoper issues scoped tokens
- Every authorization decision is audit-logged with tamper-evident hash chain
- Default-deny with fail-closed behavior on all error paths
- Git worktrees are NOT treated as security sandboxes (explicit limitation)
- Defense-in-depth: even if an isolation layer fails, Dharma policy still applies

## Compliance

- POL-SEC-001: Dharma does not store credentials — it scopes access to them
- POL-SEC-002: Least-privilege is Dharma's core function
- POL-DEV-002: Dharma milestones require separate human approval
- POL-DEV-006: Dharma does not merge its own PRs
- Architecture Principle 2: Dharma is a tool, not an agent
- Architecture Principle 3: Dharma must exist before Hanuman executes code
- Architecture Principle 5: Deterministic policy enforcement
- Architecture Principle 10: Human accountability for policy changes

## Amendments (Conditional Approval, 2026-12-11)

The following amendments are mandatory conditions of approval:

1. **PDP/PEP separation** — Dharma explicitly distinguishes Policy
   Decision Point (deterministic evaluation) from Policy Enforcement
   Points (interceptors at execution boundaries). See §15.1 of the
   architecture document.

2. **In-process Python is NOT a security sandbox** — The policy engine
   is a decision function, not an isolation boundary. OS-level
   mechanisms provide isolation (M4.3).

3. **Policy hierarchy** — Four layers: organization (Playbook) →
   platform invariants → repository policies → task capabilities.
   Lower layers may restrict but not override higher mandatory rules.
   Human approval is authorization evidence, not unrestricted override.

4. **Policy schema** — Strict validation, schema versioning, default
   deny, explicit deny precedence, no arbitrary Python expressions or
   executable YAML. Unknown fields rejected. See §15.4.

5. **Progressive autonomy** — Four levels (L0–L3), task-scoped. No
   level permits merging own PRs, modifying policies, accessing master
   credentials, self-elevation, disabling audit, or bypassing
   enforcement. See §15.5.

6. **Audit** — Hash-chain tamper-evidence with canonical serialization,
   concurrency handling, fail-closed on persistence failure. Hash
   chaining alone cannot prevent log deletion by attackers with
   filesystem privileges. External anchoring is future work.

7. **Credential governance** — Governed Triveni access is the primary
   mechanism. Env-var scoping is supplementary. Capability objects
   for native agents; scoped gateway credentials for external processes.
   LLMMayaAgent is a direct-provider bypass that must be governed or
   disabled before autonomous execution.

8. **Execution isolation** — Layered, pluggable `ExecutionSandbox`
   interface. WSL2 is not sufficient alone. Worktrees + subprocess
   restrictions are not secure isolation. Fail closed when adequate
   sandbox unavailable. Final backend selection is M4.3.

9. **M4.1 scope** — Dharma Core: interfaces, strict policy schema and
   validation, immutable policy registry, deterministic evaluator,
   authorization models, enforcement gateway abstraction, structured
   audit logger, chain verification, sanitization, fail-closed, tests.
   Does NOT establish secure autonomous execution alone.

10. **Sequential gates** — M4.1 → M4.2 → M4.3, each with separate human
    approval before proceeding.