"""
SimplyConvertFile - Universal File Format Converter for Linux.

A standalone application for converting files between 80+ formats including
images, videos, audio, documents, spreadsheets, presentations, markup,
data formats, and archives.

Originally developed as a Nemo file manager action (convert-file@thigschuch),
now available as a standalone Linux application with GTK 3 UI.
"""

FALLBACK_VERSION = "2.0.1"  # For editable/dev installs

APP_NAME = "SimplyConvertFile"
APP_ID = "simplyconvertfile"
APP_DISPLAY_NAME = "Simply Convert File"
APP_DESCRIPTION = "Converts a file to a different format"
APP_AUTHOR = "thigschuch"
APP_URL = "https://github.com/ThigSchuch/SimplyConvertFile"


def __getattr__(name: str) -> str:
    """Resolve ``__version__`` on first use.

    Reading the installed package metadata is slow and only ``--version``
    needs it, so it is not done when the package is imported.

    Args:
        name: Attribute that was not found in the module.

    Returns:
        str: The installed version, or the fallback when it cannot be read.

    Raises:
        AttributeError: If the attribute is not ``__version__``.
    """
    if name != "__version__":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    try:
        from importlib.metadata import version

        return version("simplyconvertfile")
    except Exception:
        return FALLBACK_VERSION
