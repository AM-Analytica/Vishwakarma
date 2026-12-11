# Vishwakarma — Architecture Principles

> **Sankalp se srishti. Ideas to inception.**

These principles guide architectural decisions for Vishwakarma. They are
authoritative for all agents and humans working on the project. Individual
milestones may make scoped exceptions, but deviations must be documented in
an ADR with rationale.

The AI Engineering Playbook (v1.0.0) remains the authoritative source for
organization-wide engineering governance. This document provides
project-specific architectural principles that complement — and do not
override — the Playbook.

## 1. Minimum Viable Agency

An agent should do the minimum necessary to accomplish its task. Don't
add autonomy, tool access, or execution scope that isn't needed for the
current milestone. Hanuman doesn't need shell access until it can be
governed by Dharma. Maya doesn't need tool calling until a use case
requires it.

## 2. Agent versus Deterministic Tool Separation

Agents (Maya, Hanuman) make LLM-powered decisions. Deterministic tools
(Triveni, WorktreeManager, Dharma) enforce rules and provide
infrastructure. Agents do not implement policy. Tools do not make
LLM-powered decisions. This separation prevents policy bypass through
agent autonomy.

## 3. Architecture Before Execution

No agent executes code, shell commands, or external tools until the
governance architecture (Dharma) that authorizes and constrains that
execution is implemented and tested. The sequence is: design →
implement governance → implement execution → validate.

## 4. Independent Verification

Every component must be independently testable. Mock dependencies for
unit tests. Opt-in integration tests for live validation. No component
should require another component's runtime to test its own logic.

## 5. Deterministic Policy Enforcement

Policy decisions (Dharma) must be deterministic — no LLM-based judgment
calls for security-relevant decisions. The same input must always produce
the same allow/deny decision. Non-determinism is acceptable in creative
tasks (Maya's design), never in governance.

## 6. Shared Authoritative Context

All agents share a single authoritative source for configuration,
profiles, credentials, and policies. Triveni is the authoritative LLM
gateway. ProfileRegistry is the authoritative profile source. Dharma is
the authoritative policy source. No agent maintains its own private
configuration that bypasses these authorities.

## 7. Progressive Autonomy

Agents gain capabilities incrementally, in dependency order. Maya gained
LLM power (M2) before Hanuman. Hanuman will gain LLM power (M3) only
after Dharma governance exists (M4). Each capability addition requires
explicit approval.

## 8. Dependency-Aware Parallelism

Where milestones have no technical dependency, they may proceed in
parallel. Where dependencies exist, the dependency must complete first.
M2.3 (Maya→Triveni) has no dependency on M3.1 (WorktreeManager).
M3 (Hanuman LLM) depends on M4 (Dharma).

## 9. Resource Proportionality

Infrastructure should match the workload. Embedded Triveni for
in-process agents. HTTP Triveni only when external clients require it.
Docker sandboxing only when local process isolation is insufficient.
Don't introduce operational complexity before it's needed.

## 10. Human Accountability

Agents propose, humans approve. No agent merges its own PRs, tags its own
releases, or approves its own milestones. The AI Engineering Playbook
governs this relationship. Human approval is the final gate for all
production changes.

## 11. Evidence-Driven Architectural Evolution

Architecture changes are justified by evidence — research documents,
POCs, threat assessments. M3.2 research corrected an incorrect
assumption about OpenRouter. Dharma's threat assessment will justify its
execution isolation design. Don't design from assumptions; design from
verified findings.