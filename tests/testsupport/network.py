"""Network guard used by the test session."""

from typing import Any, NoReturn


class NetworkAccessError(OSError):
    """Raised when code under test tries to reach the network."""


def blocked_network(*args: Any, **kwargs: Any) -> NoReturn:
    """Refuse every outgoing connection.

    Args:
        *args: Ignored.
        **kwargs: Ignored.

    Raises:
        NetworkAccessError: Always.
    """
    raise NetworkAccessError("Network access is disabled during tests")
