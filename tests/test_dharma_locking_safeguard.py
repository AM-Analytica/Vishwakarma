"""Focused regression test for M4.1 final locking safeguard.

Verifies that when msvcrt.locking is available but reports contention
(OSError from the lock call), the audit logger does NOT fall back to
PID-based locking. It must fail closed immediately.
"""

import os
import pytest
import sys
from unittest.mock import patch, MagicMock

from vishwakarma.dharma.audit import AuditLogger
from vishwakarma.dharma.exceptions import AuditPersistenceError


class TestMsvcrtLockingSafeguard:
    """Verify msvcrt.locking contention does not fall back to PID."""

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-specific test")
    def test_msvcrt_contention_does_not_fall_back(self, tmp_path):
        """When msvcrt.locking raises OSError (contention), the logger
        must raise AuditPersistenceError immediately — NOT fall back
        to PID-based locking.

        If it fell back to PID-based, a second writer could acquire
        the lock via O_EXCL while the first still holds the msvcrt lock,
        resulting in two concurrent writers.
        """
        log_path = str(tmp_path / "audit.log")
        lock_path = log_path + ".lock"

        # Create the lock file first (so msvcrt.locking will fail)
        with open(lock_path, "w") as f:
            f.write(f"{os.getpid()}\n")

        # Mock msvcrt to be available but locking to fail with OSError
        mock_msvcrt = MagicMock()
        mock_msvcrt.LK_NBLCK = 1
        mock_msvcrt.locking = MagicMock(side_effect=OSError("Lock denied"))

        with patch.dict("sys.modules", {"msvcrt": mock_msvcrt}):
            with pytest.raises(AuditPersistenceError, match="Cannot acquire"):
                AuditLogger(log_path)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-specific test")
    def test_msvcrt_unavailable_falls_to_pid(self, tmp_path):
        """When msvcrt is unavailable (ImportError), PID-based fallback
        is used. This is the only path where PID-based locking is
        appropriate — when the OS-managed mechanism doesn't exist."""
        log_path = str(tmp_path / "audit.log")

        # Mock msvcrt to raise ImportError
        with patch.dict("sys.modules", {"msvcrt": None}):
            # This should fall back to PID-based and succeed
            # (since no lock file exists yet)
            logger = AuditLogger(log_path)
            logger.create_and_log(agent_id="test", action="t", decision="allow")
            logger.release()

        # Verify the log was written
        from vishwakarma.dharma.audit import AuditVerifier
        is_valid, reason = AuditVerifier.verify_file(log_path)
        assert is_valid is True