# PROJECT-STATE.md — Vishwakarma Current State

> **Authoritative session checkpoint. Read this at the start of every session.**
> Update before context compaction, session termination, or milestone handover.

## Current Milestone

**M4.3.2.2** — Released via [PR #11](https://github.com/AM-Analytica/Vishwakarma/pull/11).
See [release and expired exception](../CHANGELOG.md) and
[workflow evidence](validation/codex-workflow-validation.md).

**M4.3.2** — Released. `milestone-4.3.2` tag on `ae6dbf2`.
**M4.3.2.1** — Released. `milestone-4.3.2.1` tag on `036929e`.
Codex validated the Windows development and WSL testing workflow through PR creation.

## Release Tags

| Tag | SHA | Status |
|-----|-----|--------|
| milestone-4.0.0 | `6992e38` | Released |
| milestone-4.2.0 | `d26d01d` | Released (preserved) |
| milestone-4.2.1 | `d13af32` | Released |
| milestone-4.3.0 | `06ad44a` | Released |
| milestone-4.3.1 | `0f9cadf` | Released |
| milestone-4.3.2 | `ae6dbf2` | Released |
| milestone-4.3.2.1 | `036929e` | Released |
| milestone-4.3.2.2 | `169ed6c` | Released |

## Active PR

| PR | Branch | Head | Status |
|----|--------|------|--------|
| #2 | milestone/2.3-maya-triveni | — | OPEN (stale) |

The [closure PR](https://github.com/AM-Analytica/Vishwakarma/pulls?q=head%3Adocs%2F4.3.2.2-closure)
tracks the documentation head and review for `docs/4.3.2.2-closure`.

## Regression Baseline

`uv run pytest -q` → 530 passed, 49 skipped, 0 failures.
Historical Docker baseline only (575 passed, 4 skipped). ARM64 validation is pending.

## Sandbox Implementation Status

- **Package:** `src/vishwakarma/sandbox/` (9 modules)
- **Controls:** 21/22 implemented (C-22 deferred to M4.3.4)
- **Lifecycle:** Persistent container session (docker run -d + docker exec)
- **Admission:** AdmissionController, 5 GB budget, thread-safe
- **Images:** Allowlist: python:3.12-slim, alpine:3.21, node:22-slim

## Infrastructure

- WSL2 Ubuntu 24.04, kernel 6.18.58.1, systemd, user `vishwakarma` (uid 1000)
- Docker Engine 29.10.2 rootless, socket `unix:///run/user/1000/docker.sock`
- `.wslconfig`: 6GB memory, 4 processors, 2GB swap

## Blockers

- [Tag naming conflict](ROADMAP.md#release-blocker-and-technical-debt) blocks the next release.
- M4.3.3 requires owner authorization and ARM64 Docker preflight.

## Next Authorized Action

Await owner review of the closure documentation. The tag exception has expired.
Hermes remains available for independent validation and local infrastructure testing.
M4.3.3 not yet authorized — await human authorization.

## Deferred Work

| Item | Milestone | Status |
|------|-----------|--------|
| Dharma sandbox integration | M4.3.3 | Not authorized |
| Source snapshot transfer | M4.3.3 | Not authorized |
| Artifact validation (POC-17) | M4.3.3 | Not authorized |
| Independent watchdog (C-22) | M4.3.4 | Not authorized |
| Functional Hanuman | Later | Not authorized |
| Cloud execution | Future | Not authorized |
