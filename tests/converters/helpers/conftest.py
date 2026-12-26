"""Parametrization shared by the converter helper tests."""

from typing import Dict

import pytest

AWKWARD_STEMS: Dict[str, str] = {
    "space": "my file",
    "apostrophe": "it's mine",
    "parentheses": "report (final)",
    "ampersand": "R&D plan",
    "semicolon": "a;b",
    "pipe": "one | two",
    "percent": "100% done",
    "dollar": "cost $5",
    "unicode": "résumé 日本語",
    "brackets": "[draft] v2",
    "leading_dash": "-leading",
    "double_quote": 'say "hi"',
    "chain_text": "Tom && Jerry",
}


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Parametrize the file name arguments requested by the helper tests.

    ``awkward_stem`` receives every awkward name. ``pipeline_stem`` receives the
    same names without the one that embeds a chain separator, which has its own
    dedicated tests.

    Args:
        metafunc: Pytest object describing the test being collected.
    """
    if "awkward_stem" in metafunc.fixturenames:
        metafunc.parametrize(
            "awkward_stem", list(AWKWARD_STEMS.values()), ids=list(AWKWARD_STEMS)
        )
    if "pipeline_stem" in metafunc.fixturenames:
        pipeline_names = {
            name: stem for name, stem in AWKWARD_STEMS.items() if name != "chain_text"
        }
        metafunc.parametrize(
            "pipeline_stem", list(pipeline_names.values()), ids=list(pipeline_names)
        )
