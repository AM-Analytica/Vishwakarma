# ROADMAP.md — Vishwakarma Milestone Sequence

> **Authoritative milestone registry. Reference, do not duplicate.**

## Released Milestones

| Milestone | Tag | Summary |
|-----------|-----|---------|
| M1.0 | milestone-1.0.0 | Brahma, Maya, Hanuman skeleton |
| M1.2 | milestone-1.2.0 | Foundation hardening |
| M2.0 | milestone-2.0.0 | LLM-powered Maya |
| M2.1 | milestone-2.1.0 | Live validation |
| M2.2 | milestone-2.2.0 | Triveni embedded LLM gateway |
| M2.2.1 | milestone-2.2.1 | Triveni fixes |
| M2.2.2 | milestone-2.2.2 | GitHub governance |
| M2.3 | milestone-2.3.0 | Maya migration to Triveni |
| M3.0 | milestone-3.0-research | Hanuman/Triveni research |
| M3.1 | milestone-3.1.0 | Workspace management |
| M4.0 | milestone-4.0.0 | Dharma architecture |
| M4.2 | milestone-4.2.0 | Dharma authorization |
| M4.2.1 | milestone-4.2.1 | Corrective release (restored tests) |
| M4.3.0 | milestone-4.3.0 | Secure execution architecture |
| M4.3.1 | milestone-4.3.1 | Isolation POC (15/15 experiments) |
| M4.3.2 | milestone-4.3.2 | ExecutionSandbox Foundation (21/22 controls) |

## Active / Pending

| Milestone | Branch | Status | Acceptance |
|-----------|--------|--------|------------|
| M4.3.2.1 | milestone/4.3.2.1-context-optimization | In progress | Context optimization, docs only |

## Upcoming (Not Authorized)

| Milestone | Dependencies | Scope |
|-----------|-------------|-------|
| M4.3.3 | M4.3.2 accepted + M4.3.2.1 | Dharma + WorkspaceManager integration, source transfer, artifact validation (POC-17) |
| M4.3.4 | M4.3.3 | Independent watchdog (C-22), durable lifecycle recovery |
| M4.3.5 | M4.3.4 | Security acceptance, adversarial testing |

## Key Dependencies

```
M4.3.2 (Released) → M4.3.2.1 (In progress, docs only)
                  → M4.3.3 (Requires M4.3.2 + M4.3.2.1)
                  → M4.3.4 (Requires M4.3.3)
                  → M4.3.5 (Requires M4.3.4)
```

## Acceptance Gates

Each milestone requires:
1. All acceptance criteria met
2. Regression tests pass (no new failures)
3. Secret scanning passes
4. PR reviewed and squash-merged by owner
5. Annotated tag created and verified
6. Prior tags preserved
