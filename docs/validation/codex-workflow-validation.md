# M4.3.2.2 local Codex workflow validation

## Objective and scope

The owner approved a documentation-only trial from a clean Windows checkout
through a draft PR for human review. Playbook v1.0.0 (5cec6f1) applies.
The approved branch follows WF-DEV-002. No policy exception was requested.

## Implementation and authentication

Use Windows PowerShell in `C:\Github\Vishwakarma` for editing, Git and GitHub.
Check `git status -sb`, fetch origin, fast-forward main and create
`docs/4.3.2.2-codex-validation`. Confirm both identities with
`git var GIT_AUTHOR_IDENT` and `git var GIT_COMMITTER_IDENT`.
Repository-local attribution uses the email from a prior GitHub-linked
commit by the same account. Global settings remain unchanged.

Read the existing GH_TOKEN from the process environment. Check the login
and repository permissions with GitHub's user and repository endpoints.
The account anton-amanalytica has push access with admin and maintain false.
Use a command-scoped HTTPS credential helper for Git that reads the variable
only on credential lookup. Never put its value in a URL or command line.
Check the remote branch, PR author, head SHA and both CI jobs after pushing.

## WSL quality gates

From the same checkout run `wsl -d Ubuntu-24.04 -- bash -l`. In Linux,
confirm the working directory is `/mnt/c/Github/Vishwakarma`. The 3.12 pin
matches the manifest and lockfile range (>=3.11, <3.13). Use a fresh Linux
directory for the environment and packages on each run.

```bash
set -eu
unset GH_TOKEN GITHUB_TOKEN OPENROUTER_API_KEY VISHWAKARMA_INTEGRATION_TEST VISHWAKARMA_DOCKER_TEST
work=$(mktemp -d)
export UV_PROJECT_ENVIRONMENT="$work/venv"
uv sync --frozen --python 3.12
uv lock --check
uv build --out-dir "$work/dist"
uv run --locked pytest -q -rs
```

## Architecture, files and dependencies

No design changes, new application behavior or dependency changes.
This report and the project checkpoint are the only intended changes.
New feature tests are inapplicable. Existing failure paths run with pytest.

## Review and traceability

### Build, tests and security

On Ubuntu 24.04 (WSL2 ARM64), Python 3.12.3 and uv 0.14.0 installed
the frozen dependencies, validated the lock and built the sdist and wheel.
The default regression run passed 530 tests with zero failures and 49 skips.
Docker Engine 29.10.2 responded. Docker integration and live provider
tests require separate opt-in and stayed disabled. No paid inference ran.

The Windows staged-change scan checked common credential patterns and
the current token without printing matches. Review the staged diff manually
and run `git diff --cached --check`. CI runs Gitleaks with the repository
configuration and repeats pytest on Linux. Verify both push and PR runs.

### Known limitations and deviations

Windows Git and the GitHub API can use the existing process credential
independently of CLI installation. When available, run `gh api user --jq .login`
in Windows with GH_TOKEN inherited. Avoid storing a second login.
Local pattern checks have narrower coverage than CI Gitleaks.
The owner approved the docs branch prefix. No scope changes.

### Outstanding issues and references

Base commit 5c8bc2e0f506d1ea8ab15d33de7c5f0f4bbf5de0.
Use the [branch PR](https://github.com/AM-Analytica/Vishwakarma/pulls?q=head%3Adocs%2F4.3.2.2-codex-validation)
for the final SHA, CI results and review history. Tag pending merge.
Human review and merge remain outstanding. M4.3.3 is outside scope.
