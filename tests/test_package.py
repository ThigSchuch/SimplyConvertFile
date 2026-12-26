"""Tests for the package module: lazy version and light imports."""

import importlib.metadata
import os
import subprocess
import sys
from pathlib import Path
from typing import List

import pytest

import simplyconvertfile

SOURCE_DIRECTORY = Path(simplyconvertfile.__file__).resolve().parent.parent
TESTS_DIRECTORY = Path(__file__).resolve().parent
FAKE_GI_SETUP = "from testsupport import fake_gi; fake_gi.install()"
IMPORT_TIMEOUT_SECONDS = 60
SLOW_MODULES = ("urllib.request", "importlib.metadata")


def loaded_slow_modules(statement: str) -> List[str]:
    """Run a statement in a fresh interpreter and list the slow modules it loaded.

    The interpreter gets the fake ``gi`` of the test suite, because PyGObject is
    not installed on every machine that runs the tests.

    Args:
        statement: Python statement to execute before inspecting ``sys.modules``.

    Returns:
        List[str]: Names from ``SLOW_MODULES`` that ended up imported.
    """
    code = (
        f"import sys; {FAKE_GI_SETUP}; {statement}; "
        f"print(*[name for name in {SLOW_MODULES!r} if name in sys.modules])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=IMPORT_TIMEOUT_SECONDS,
        env={
            "PYTHONPATH": os.pathsep.join(
                [str(SOURCE_DIRECTORY), str(TESTS_DIRECTORY)]
            ),
            "PATH": "",
        },
        check=True,
    )
    return result.stdout.split()


class TestLazyVersion:
    """``__version__`` is resolved on first use."""

    def test_version_comes_from_the_installed_metadata(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The value is whatever the package metadata reports."""
        monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.9.9")

        assert simplyconvertfile.__version__ == "9.9.9"

    def test_version_falls_back_when_the_metadata_cannot_be_read(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An editable or source checkout still reports a version."""

        def missing(name: str) -> str:
            raise importlib.metadata.PackageNotFoundError(name)

        monkeypatch.setattr(importlib.metadata, "version", missing)

        assert simplyconvertfile.__version__ == simplyconvertfile.FALLBACK_VERSION

    def test_unknown_attributes_still_raise(self) -> None:
        """Only ``__version__`` is resolved lazily."""
        with pytest.raises(AttributeError, match="no attribute 'missing'"):
            simplyconvertfile.missing


class TestStartupImports:
    """Modules that only rare code paths need are not imported at startup."""

    def test_importing_the_package_does_not_read_the_metadata(self) -> None:
        """Reading the installed metadata waits for the first ``__version__``."""
        assert loaded_slow_modules("import simplyconvertfile") == []

    def test_importing_the_entry_point_skips_the_slow_modules(self) -> None:
        """Neither the network stack nor the metadata reader loads with ``main``."""
        assert loaded_slow_modules("import simplyconvertfile.main") == []

    def test_reading_the_version_loads_the_metadata_reader(self) -> None:
        """The lazy attribute does import the reader when it is used."""
        statement = "import simplyconvertfile; simplyconvertfile.__version__"

        assert loaded_slow_modules(statement) == ["importlib.metadata"]
