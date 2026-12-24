# M4.3.3 governed transfer and publication

Status proposed for owner review. Engineering Playbook v1.0.0 at 5cec6f1.
The owner approved WP01–WP06 with explicit artifact authorization.

## Decision

The trusted orchestration layer owns a GovernedSandbox session. It verifies
the registered identity, signed capability, managed repository and task worktree
before invoking the existing sandbox protocol. Only the control plane can
destroy a session. Agents supply command arguments through trusted orchestration.

Use bounded tar pipes with docker exec and a read-back comparison for input.
The existing rootless tmpfs backend uses exec for file access. This avoids
host mounts and the earlier docker cp staging assumption. Set the working
directory at exec time to preserve non-root write access.

Treat the output archive as untrusted. Parse regular files in the requested
order and reject links, unsafe paths, collisions and incomplete data. A human
approval covers the task, repository, session, destination and archive digest.
Dharma consumes it once. Stage privately beside the worktree and rename a
complete directory into a new destination. This avoids partial application
and preserves existing files.

## Implications

The control plane must serialize worktree access and call close in a finally
block. Publication is additive. The portable path subset excludes Unicode,
spaces and Windows aliases. The scanner is heuristic and the trusted caller
must select safe tracked source files. Batches are held in memory. A failed
post-publication audit requires reconciliation before retry. See the
[validation record](../docs/validation/m4.3.3.md).
