"""Mark the tests listed in ``tests/known_bugs.txt`` as expected failures.

A listed test keeps asserting the correct behaviour. While the application bug is
there it is reported as ``xfailed``; once the bug is fixed it turns into a strict
``XPASS`` failure, which tells the developer to delete the entry.
"""

from pathlib import Path
from typing import Dict, List

import pytest

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "known_bugs.txt"
FALLBACK_REASON = "known bug in the application"


def load_registry() -> List[str]:
    """Read the node ids listed in the registry file.

    Returns:
        List[str]: One pytest node id per entry, comments and blank lines skipped.
    """
    lines = REGISTRY_PATH.read_text(encoding="utf-8").splitlines()

    return [
        line.strip()
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]


def reason_for(item: pytest.Item) -> str:
    """Build the xfail reason from the first line of the test's docstring.

    Args:
        item: Collected test.

    Returns:
        str: Short explanation of the behaviour the test expects.
    """
    docstring = getattr(getattr(item, "function", None), "__doc__", None)
    if not docstring or not docstring.strip():
        return FALLBACK_REASON

    return f"{FALLBACK_REASON}: {docstring.strip().splitlines()[0]}"


def mark_known_bugs(items: List[pytest.Item]) -> None:
    """Apply the ``known_bug`` marker and a strict xfail to the listed tests.

    Args:
        items: Every collected test, before any ``-k`` or ``-m`` deselection.

    Raises:
        pytest.exit.Exception: When an entry names a test that no longer exists
            in a file that was collected, so the registry cannot rot silently.
    """
    collected: Dict[str, pytest.Item] = {item.nodeid: item for item in items}
    collected_files = {node_id.split("::")[0] for node_id in collected}
    registry = load_registry()

    stale = [
        entry
        for entry in registry
        if entry.split("::")[0] in collected_files and entry not in collected
    ]
    if stale:
        pytest.exit(
            "tests/known_bugs.txt lists tests that do not exist:\n  "
            + "\n  ".join(stale),
            returncode=pytest.ExitCode.USAGE_ERROR,
        )

    for entry in registry:
        item = collected.get(entry)
        if item is None:
            continue
        item.add_marker(pytest.mark.known_bug)
        item.add_marker(pytest.mark.xfail(reason=reason_for(item), strict=True))
