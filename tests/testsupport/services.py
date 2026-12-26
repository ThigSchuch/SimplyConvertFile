"""The application context shared by the tests of a session."""

from functools import lru_cache

from simplyconvertfile.bootstrap import create_context
from simplyconvertfile.context import AppContext


@lru_cache(maxsize=1)
def shared_context() -> AppContext:
    """Create the application context once for the whole test session.

    Call it only after ``conftest`` has isolated ``$HOME`` and installed the fake
    GTK modules; test modules that need a message at import time can use it.

    Returns:
        AppContext: The services every test shares.
    """
    return create_context()
