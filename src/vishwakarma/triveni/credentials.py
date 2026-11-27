"""Credential resolution for Triveni.

Resolves provider credentials from environment variables using
profile credential references. Credentials are resolved lazily —
only when an enabled profile is invoked, not at initialization.

Credentials are never hardcoded, never included in configuration files,
and never appear in logs, exceptions, or response objects.
"""

import os

from .exceptions import MissingCredentialsError


class CredentialResolver:
    """Resolves provider credentials from environment variables.

    Credential resolution is lazy — credentials are read from the
    environment only when `resolve` is called, not at construction.
    This allows the application to initialize without provider credentials
    (e.g., for mock workflows).

    Agents running in the same Python process are NOT securely isolated
    from environment variables or provider credentials. Dependency injection
    is an architectural boundary, not a security sandbox.
    """

    def resolve(self, credential_ref: str) -> str:
        """Resolve a credential from an environment variable.

        Args:
            credential_ref: The environment variable name to read.

        Returns:
            The credential value from the environment.

        Raises:
            MissingCredentialsError: If the environment variable is not set
                or is empty. The error message contains the variable name
                but never the credential value.
        """
        value = os.environ.get(credential_ref, "")
        if not value:
            raise MissingCredentialsError(
                f"Credentials not set: environment variable '{credential_ref}' is not set or empty"
            )
        return value