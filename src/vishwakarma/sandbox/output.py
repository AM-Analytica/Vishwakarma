"""Bounded streaming output capture for sandbox execution.

Implements C-17: concurrent draining of stdout and stderr with bounded
retained payload sizes. Prevents unbounded memory consumption in the
trusted control plane.

Limits refer to retained payload bytes, not total Python process memory
(which includes interpreter overhead, buffering, thread stacks, etc.).

Design:
- Two background threads drain stdout and stderr concurrently.
- No deadlock when either stream fills.
- Truncation is explicit and recorded in OutputLimitExceeded metadata.
- Cancellation is reliable — threads are daemon threads.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from .models import OutputCapture, OutputLimitExceeded


class _StreamDrainer(threading.Thread):
    """Background thread that drains a pipe into a bounded buffer.

    Implements streaming truncation: once max_bytes is reached, the
    remaining stream is consumed but not retained. This prevents the
    writer from blocking (deadlock) while bounding control-plane memory.
    """

    def __init__(
        self,
        pipe,
        max_bytes: int,
        name: str = "stream-drainer",
    ):
        super().__init__(daemon=True, name=name)
        self._pipe = pipe
        self._max_bytes = max_bytes
        self._chunks: list[bytes] = []
        self._total_bytes = 0
        self._retained_bytes = 0
        self._truncated = False
        self._stop_event = threading.Event()

    def run(self) -> None:
        """Drain the pipe in chunks until EOF or stop."""
        chunk_size = 65536  # 64 KB chunks
        try:
            while not self._stop_event.is_set():
                chunk = self._pipe.read(chunk_size)
                if not chunk:
                    break
                self._total_bytes += len(chunk)
                if self._retained_bytes < self._max_bytes:
                    remaining = self._max_bytes - self._retained_bytes
                    if len(chunk) <= remaining:
                        self._chunks.append(chunk)
                        self._retained_bytes += len(chunk)
                    else:
                        self._chunks.append(chunk[:remaining])
                        self._retained_bytes = self._max_bytes
                        self._truncated = True
                # Continue reading to drain the pipe (prevent deadlock)
        except (OSError, ValueError):
            pass

    def stop(self) -> None:
        """Signal the drainer to stop."""
        self._stop_event.set()

    @property
    def retained_data(self) -> bytes:
        """Concatenate retained chunks into a single bytes object."""
        return b"".join(self._chunks)

    @property
    def total_bytes(self) -> int:
        """Total bytes seen (may exceed retained bytes if truncated)."""
        return self._total_bytes

    @property
    def truncated(self) -> bool:
        """True if output was truncated."""
        return self._truncated


class BoundedOutputCapture:
    """Captures stdout and stderr from a subprocess with bounded retention.

    Uses two daemon threads to drain concurrently — no deadlock when
    either stream fills. Retained payload is limited to max_stdout_bytes
    and max_stderr_bytes.
    """

    @staticmethod
    def capture(
        process,
        max_stdout_bytes: int = 10_000_000,
        max_stderr_bytes: int = 10_000_000,
        timeout: Optional[float] = None,
    ) -> OutputCapture:
        """Capture output from a running subprocess.

        Args:
            process: A subprocess.Popen instance with stdout and stderr pipes.
            max_stdout_bytes: Maximum retained stdout payload (default 10 MB).
            max_stderr_bytes: Maximum retained stderr payload (default 10 MB).
            timeout: Optional wall-clock timeout for the capture.

        Returns:
            OutputCapture with bounded stdout, stderr, and truncation metadata.
        """
        stdout_drainer = _StreamDrainer(
            process.stdout, max_stdout_bytes, name="stdout-drainer"
        )
        stderr_drainer = _StreamDrainer(
            process.stderr, max_stderr_bytes, name="stderr-drainer"
        )

        stdout_drainer.start()
        stderr_drainer.start()

        # Wait for process to complete (with optional timeout)
        if timeout is not None:
            process.wait(timeout=timeout)
        else:
            process.wait()

        # Signal drainers to stop and wait for them
        stdout_drainer.stop()
        stderr_drainer.stop()
        stdout_drainer.join(timeout=5)
        stderr_drainer.join(timeout=5)

        return OutputCapture(
            stdout=stdout_drainer.retained_data,
            stderr=stderr_drainer.retained_data,
            limit_exceeded=OutputLimitExceeded(
                stdout_truncated=stdout_drainer.truncated,
                stderr_truncated=stderr_drainer.truncated,
                stdout_original_bytes=stdout_drainer.total_bytes,
                stderr_original_bytes=stderr_drainer.total_bytes,
            ),
        )
