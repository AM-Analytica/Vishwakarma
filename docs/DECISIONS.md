# DECISIONS.md — Approved Architectural Decisions Index

> **Index of ADRs and approved decisions. Full text in `decisions/`.**

## ADR Index

| ADR | Title | Date | Status | File |
|-----|-------|------|--------|------|
| ADR-01 | Tech stack: Python + LangGraph | 2026-11-25 | Accepted | `decisions/2026-11-25-01-tech-stack.md` |
| ADR-02 | Project name: Vishwakarma | 2026-11-25 | Accepted | `decisions/2026-11-25-02-project-name.md` |
| ADR-03 | Milestone 1 approval | 2026-11-25 | Accepted | `decisions/2026-11-25-03-milestone-1-approval.md` |
| ADR-04 | M1.2 foundation hardening | 2026-11-25 | Accepted | `decisions/2026-11-25-04-milestone-1.2.md` |
| ADR-05 | M2 LLM-powered Maya | 2026-11-25 | Accepted | `decisions/2026-11-25-05-milestone-2-llm-maya.md` |
| ADR-06 | M2.1 live validation | 2026-11-25 | Accepted | `decisions/2026-11-25-06-milestone-2.1.md` |
| ADR-07 | M2.2 Triveni gateway | 2026-11-25 | Accepted | `decisions/2026-11-25-07-milestone-2.2-triveni.md` |
| ADR-08 | M2.2.1 embedded Triveni | 2026-11-25 | Accepted | `decisions/2026-11-25-08-milestone-2.2.1.md` |
| ADR-09 | M2.2.2 GitHub governance | 2026-11-27 | Accepted | `decisions/2026-11-27-09-milestone-2.2.2.md` |
| ADR-10 | M3.1 workspace management | 2026-11-27 | Accepted | `decisions/2026-11-27-10-milestone-3.1.md` |
| ADR-11 | M2.3 Maya migration to Triveni | 2026-11-30 | Accepted | `decisions/2026-11-30-11-milestone-2.3.md` |
| ADR-12 | Dharma architecture | 2026-12-11 | Accepted | `decisions/2026-12-11-12-dharma-architecture.md` |
| ADR-13 | Secure execution backend | 2026-12-12 | Accepted | `docs/2026-12-12-milestone-4.3-secure-execution-architecture.md` §ADR-13 |

## Key Approved Decisions (Non-ADR)

| Decision | Source | Status |
|----------|--------|--------|
| Rootless Docker Engine in WSL2 as reference backend | M4.3.0 acceptance | Accepted |
| Direct argv execution via wsl.exe --exec | M4.3.0 acceptance | Accepted |
- Backend-independent ExecutionSandbox interface | M4.3.0 acceptance | Accepted |
| Read-only rootfs + bounded tmpfs | M4.3.0 acceptance | Accepted |
| Ownership-based discovery, targeted cleanup (no prune) | M4.3.0 acceptance | Accepted |
| Bounded streaming output (10MB+10MB) | M4.3.2 acceptance | Accepted |
| Persistent container lifecycle (docker run -d + exec) | M4.3.2 validation | Accepted |
| Image allowlist + digest verification | M4.3.2 validation | Accepted |
| Aggregate admission: 5GB budget, thread-safe | M4.3.2 validation | Accepted |
| Standard max concurrent = 1 (not 2) | M4.3.0 acceptance | Accepted |
| Swap not counted as guaranteed memory | M4.3.0 acceptance | Accepted |
| Cloud execution deferred | M4.3.0 acceptance | Accepted |
| No automatic downgrade to subprocess | M4.3.0 acceptance | Accepted |
| C-22 independent watchdog deferred to M4.3.4 | M4.3.0 acceptance | Accepted |
| Squash-merge only (no merge-commit, no rebase) | Repo settings | Enforced |
| Agent work uses dedicated GitHub account (anton-amanalytica) | POL-SEC-003 | Enforced |
