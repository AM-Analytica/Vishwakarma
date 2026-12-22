# Release history

## M4.3.2.2 — Local Codex workflow validation

[PR #11](https://github.com/AM-Analytica/Vishwakarma/pull/11) documented
Windows development and isolated WSL testing. Reviewed head
`f6a7a81fbb04110cc2a8f8b16cda8ecb9e5d62b3` and merge
`169ed6c30cbd5f4aa2a89cc3804576e319abdab2` shared tree
`042ae48afaa189d793cff1e01b0a781e3db349b0`.
[Main CI](https://github.com/AM-Analytica/Vishwakarma/actions/runs/50904516660)
passed tests and Gitleaks. Post-merge packaging passed. WSL regression
passed 530 tests with 49 skips (45 Docker, two Windows, two live provider).

### WF-REL-002 exception record

On 2026-12-21 the project owner explicitly approved a one-time exception
to POL-GIT-006 (Engineering Playbook v1.0.0, 5cec6f1) to preserve the
historical milestone naming convention. It covers only creation, push
and verification of the annotated tag `milestone-4.3.2.2` on
`169ed6c30cbd5f4aa2a89cc3804576e319abdab2`.
It expires immediately upon successful remote verification. No existing
tag may change. The approval grants no precedent for future releases.

**Expired at 2026-12-21 21:43:00 UTC.** Remote tag object
`2cbaf67fbb0779b96b01895b2c468cfeb246bcd7` peeled to the approved merge.
Before and after comparison showed one addition and all 18 prior refs unchanged.
