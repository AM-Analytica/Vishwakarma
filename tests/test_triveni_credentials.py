"""Tests for Triveni credential resolution."""

import pytest

from vishwakarma.triveni.credentials import CredentialResolver
from vishwakarma.triveni.exceptions import MissingCredentialsError


class TestCredentialResolver:
    """Tests for credential resolution."""

    def test_resolve_success(self, monkeypatch):
        """Should resolve a credential from the environment."""
        monkeypatch.setenv("TEST_CRED_KEY", "test-secret-value")
        resolver = CredentialResolver()
        value = resolver.resolve("TEST_CRED_KEY")
        assert value == "test-secret-value"

    def test_resolve_missing_raises(self, monkeypatch):
        """Should raise MissingCredentialsError when env var is not set."""
        monkeypatch.delenv("MISSING_CRED", raising=False)
        resolver = CredentialResolver()
        with pytest.raises(MissingCredentialsError, match="MISSING_CRED"):
            resolver.resolve("MISSING_CRED")

    def test_resolve_empty_raises(self, monkeypatch):
        """Should raise MissingCredentialsError when env var is empty."""
        monkeypatch.setenv("EMPTY_CRED", "")
        resolver = CredentialResolver()
        with pytest.raises(MissingCredentialsError, match="EMPTY_CRED"):
            resolver.resolve("EMPTY_CRED")

    def test_error_message_no_credential_value(self, monkeypatch):
        """Error message must not contain the credential value."""
        monkeypatch.delenv("MISSING_CRED", raising=False)
        resolver = CredentialResolver()
        try:
            resolver.resolve("MISSING_CRED")
        except MissingCredentialsError as e:
            assert "MISSING_CRED" in str(e)
            # No actual credential value in the message
            assert "sk-" not in str(e)

    def test_lazy_resolution(self, monkeypatch):
        """CredentialResolver should not read env at construction time."""
        # Construct with no env set
        resolver = CredentialResolver()
        # Now set the env
        monkeypatch.setenv("LATE_CRED", "late-value")
        value = resolver.resolve("LATE_CRED")
        assert value == "late-value"

    def test_multiple_profiles_share_credential(self, monkeypatch):
        """Same credential ref should resolve for different profiles."""
        monkeypatch.setenv("SHARED_CRED", "shared-secret")
        resolver = CredentialResolver()
        v1 = resolver.resolve("SHARED_CRED")
        v2 = resolver.resolve("SHARED_CRED")
        assert v1 == v2 == "shared-secret"