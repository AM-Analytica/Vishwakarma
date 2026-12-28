# ROADMAP.md — Vishwakarma Milestone Sequence

> **Authoritative milestone registry. Reference, do not duplicate.**

## Released Milestones

| Milestone | Tag | Summary |
|-----------|-----|---------|
| M1.0 | milestone-1.0.0 | Brahma, Maya, Vishnu skeleton |
| M1.2 | milestone-1.2.0 | Foundation hardening |
| M2.0 | milestone-2.0.0 | LLM-powered Maya |
| M2.1 | milestone-2.1.0 | Live validation |
| M2.2 | milestone-2.2.0 | Triveni embedded LLM gateway |
| M2.2.1 | milestone-2.2.1 | Triveni fixes |
| M2.2.2 | milestone-2.2.2 | GitHub governance |
| M2.3 | milestone-2.3.0 | Maya migration to Triveni |
| M3.0 | milestone-3.0-research | Vishnu/Triveni research |
| M3.1 | milestone-3.1.0 | Workspace management |
| M4.0 | milestone-4.0.0 | Dharma architecture |
| M4.2 | milestone-4.2.0 | Dharma authorization |
| M4.2.1 | milestone-4.2.1 | Corrective release (restored tests) |
| M4.3.0 | milestone-4.3.0 | Secure execution architecture |
| M4.3.1 | milestone-4.3.1 | Isolation POC (15/15 experiments) |
| M4.3.2 | milestone-4.3.2 | ExecutionSandbox Foundation (21/22 controls) |
| M4.3.2.1 | milestone-4.3.2.1 | Context optimization |
| M4.3.2.2 | milestone-4.3.2.2 | Local Codex workflow validation ([release record](../CHANGELOG.md)) |
| M5.0 | pending | Functional Vishnu MVP (merged PR #15; historical name preserved) |
| M6.0 | pending | Veda persistent memory and session management (merged PR #17) |
| M7.0 | pending | Telegram communication adapter (merged PR #19) |

## Active / Pending

| Milestone | Branch | Status | Acceptance |
|-----------|--------|--------|------------|
| M4.3.2.2 closure | docs/4.3.2.2-closure | Closed | [PR #13](https://github.com/AM-Analytica/Vishwakarma/pull/13) merged and verified |
| M4.3.3 | feat/4.3.3-governed-sandbox-integration | Complete; release pending | [Governed sandbox, WorktreeManager, transfers and POC-17](validation/m4.3.3.md) |
| M5.0 | feat/5.0-hanuman-mvp | Complete; merged PR #15 | Functional Vishnu, governed execution, correction loop and calculator demonstration |
| M6.0 | feat/6.0-veda-mvp | Complete; merged PR #17 | SQLite projects, sessions, bounded history and CLI resume |
| M6.0 rename | feat/6.0-vishnu-rename | Complete; merged PR #18 | Focused Hanuman-to-Vishnu source/configuration/documentation rename |
| M7.0 | feat/7.0-telegram-mvp | Complete; merged PR #19 | Authorized Telegram sessions, governed tasks and approval callbacks |
| M8.0A | docs/m8.0a-local-cli-validation | Active validation | Local CLI end-to-end validation; no Telegram required |

## Upcoming (Not Authorized)

| Milestone | Dependencies | Scope |
|-----------|-------------|-------|
| M4.3.4 | M4.3.3 | Independent watchdog (C-22), durable lifecycle recovery |
| M4.3.5 | M4.3.4 | Security acceptance, adversarial testing |

## Key Dependencies

```
M4.3.2 (Released) → M4.3.2.1 (Released) → M4.3.2.2 (Released)
                  → M4.3.3 (Approved, ARM64 preflight passed)
                  → M4.3.4 (Requires M4.3.3)
                  → M4.3.5 (Requires M4.3.4)
```

## Mandatory M4.3.3 preflight

After owner authorization and before implementation, verify rootless Docker
on WSL2 ARM64. Record host and image architectures, startup and command
execution for python:3.12-slim, alpine:3.21 and node:22-slim. Run
`VISHWAKARMA_DOCKER_TEST=1 uv run pytest` in the isolated Linux environment.
Record skips, cleanup and any emulation. Resolve compatibility failures before proceeding.

## Release blocker and technical debt

- **Open governance issue, blocks next release.** AGENTS.md uses milestone
  tags while POL-GIT-006 requires three-part semantic tags prefixed with v.
  The owner must reconcile the conventions permanently through governance
  review before the next release. Preserve existing tags. The M4.3.2.2
  exception expired and cannot be reused.
- **Secret prevention.** Root `.env` lacks ignore coverage. Only config
  and infrastructure/triveni have explicit entries. Track a separate fix
  and verify with `git check-ignore -v .env` without exposing contents.
- **CI maintenance.** Review Node 20 action deprecation and forced Node 24
  execution, and the unsupported setup-uv `enable` input. Validate corrected
  action versions and inputs on both test and secret-scan jobs.

## Acceptance Gates

Each milestone requires:
1. All acceptance criteria met
2. Regression tests pass (no new failures)
3. Secret scanning passes
4. PR reviewed and squash-merged by owner
5. Annotated tag created and verified
6. Prior tags preserved
