# PROJECT-STATE.md — Vishwakarma Current State

> **Authoritative session checkpoint. Read this at the start of every session.**
> Update before context compaction, session termination, or milestone handover.

## Current Milestone

**M8.0A** — Local CLI MVP validation is authorized and in progress after M7.0 merged through PR #19.
M6.0 Veda MVP merged through PR #17; the Hanuman-to-Vishnu rename merged through PR #18.
M5.1 Git Delivery Integration is merged through PR #16. M5.0 Functional Hanuman is merged through PR #15. M4.3.3 implementation is complete
and release pending; see [implementation evidence](validation/m4.3.3.md).

**M4.3.2.2** — Formally closed after [PR #13](https://github.com/AM-Analytica/Vishwakarma/pull/13) merged at `b63943b`. Released via [PR #11](https://github.com/AM-Analytica/Vishwakarma/pull/11).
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
| None | — | — | M8.0A validation is operational; generated changes require human review |

The [M4.3.3 PR](https://github.com/AM-Analytica/Vishwakarma/pulls?q=head%3Afeat%2F4.3.3-governed-sandbox-integration)
tracks the review head for `feat/4.3.3-governed-sandbox-integration`.

## Regression Baseline

`uv run pytest -q` → baseline 530 passed, 49 skipped, 0 failures before M5.0 changes.
ARM64 preflight passed with 575 passed and 4 skipped. See the milestone evidence for current results.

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
- [Issue #12](https://github.com/AM-Analytica/Vishwakarma/issues/12) requires permanent resolution before release; it is not an M5.0 implementation blocker.

## Next Authorized Action

Complete M8.0A local CLI validation. Live LLM inference and GitHub delivery require
explicit authorization for the provider, spending limit and disposable repository.
Do not merge generated PRs or create release tags.

## Deferred Work

| Item | Milestone | Status |
|------|-----------|--------|
| Independent watchdog (C-22) | M4.3.4 | Not authorized |
| Functional Vishnu | M5.0 | Merged in PR #15 |
| Veda memory and sessions | M6.0 | Merged in PR #17 |
| Telegram communication | M7.0 | Merged in PR #19 |
| Cloud execution | Future | Not authorized |
