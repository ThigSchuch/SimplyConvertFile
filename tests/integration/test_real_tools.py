"""Run the shipped conversion templates against the real command-line tools.

The inputs are tiny files generated on the fly. A test skips itself when a tool it
needs is not installed, when a Python module used by a template is missing, or
when LibreOffice cannot open documents (a ``-core`` only install, for example).
"""

import math
import re
import shutil
import struct
import subprocess
import wave
import zipfile
import zlib
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pytest
from converters.support import END_TO_END_STEMS
from testsupport.services import shared_context

from simplyconvertfile.context import AppContext
from simplyconvertfile.converters import Converter

pytestmark = pytest.mark.real_tools

CONVERSION_TIMEOUT_MS = 120_000


def require_tool(name: str) -> None:
    """Skip the test when an executable is not installed.

    Args:
        name: Executable name.
    """
    if not shutil.which(name):
        pytest.skip(f"{name} is not installed")


def make_png(path: Path) -> None:
    """Write a valid 8x8 red PNG without any imaging library.

    Args:
        path: File to create.
    """
    rows = b"".join(b"\x00" + b"\xff\x00\x00" * 8 for _ in range(8))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def make_wav(path: Path) -> None:
    """Write one second of a sine wave.

    Args:
        path: File to create.
    """
    samples = b"".join(
        struct.pack("<h", int(8000 * math.sin(index / 10))) for index in range(8000)
    )
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(8000)
        output.writeframes(samples)


def make_zip(path: Path) -> None:
    """Write an archive holding one small text file.

    Args:
        path: File to create.
    """
    with zipfile.ZipFile(path, "w") as output:
        output.writestr("hello.txt", "hello")


def make_text(content: str) -> Callable[[Path], None]:
    """Build a maker that writes fixed text.

    Args:
        content: Text the file receives.

    Returns:
        Callable[[Path], None]: Function writing the content to a path.
    """

    def write(path: Path) -> None:
        path.write_text(content, encoding="utf-8")

    return write


def make_mp3(path: Path) -> None:
    """Generate one second of audio with ffmpeg.

    Args:
        path: File to create.
    """
    require_tool("ffmpeg")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=1", path],
        check=True,
    )


def make_mp4(path: Path) -> None:
    """Generate one second of tiny video with sound using ffmpeg.

    Args:
        path: File to create.
    """
    require_tool("ffmpeg")
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1:size=64x64:rate=5",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=1",
            "-pix_fmt",
            "yuv420p",
            "-shortest",
            path,
        ],
        check=True,
    )


def make_pdf(path: Path) -> None:
    """Turn a generated PNG into a one-page PDF with ImageMagick.

    Args:
        path: File to create.
    """
    require_tool("convert")
    seed = path.parent / "_seed.png"
    make_png(seed)
    subprocess.run(["convert", seed, path], check=True)


SAMPLE_MAKERS: Dict[str, Callable[[Path], None]] = {
    "png": make_png,
    "wav": make_wav,
    "mp3": make_mp3,
    "mp4": make_mp4,
    "zip": make_zip,
    "pdf": make_pdf,
    "json": make_text('{"a": 1, "b": [1, 2]}'),
    "csv": make_text("a,b\n1,2\n"),
    "md": make_text("# Title\n\nSome text.\n"),
    "yaml": make_text("a: 1\nb: [1, 2]\n"),
    "xml": make_text("<root><a>1</a><b>2</b></root>"),
    "html": make_text(
        "<html><head><title>T</title></head><body><p>text</p></body></html>"
    ),
    "rtf": make_text(r"{\rtf1\ansi Hello world\par}"),
}

RIFF = (0, [b"RIFF"])
MATROSKA = (0, [b"\x1a\x45\xdf\xa3"])
OGG = (0, [b"OggS"])
ZIP_LIKE = (0, [b"PK"])
FTYP = (4, [b"ftyp"])
ASF = (0, [b"0&\xb2u\x8ef\xcf\x11"])

SIGNATURES: Dict[str, Tuple[int, List[bytes]]] = {
    "JPEG": (0, [b"\xff\xd8\xff"]),
    "PNG": (0, [b"\x89PNG"]),
    "GIF": (0, [b"GIF8"]),
    "BMP": (0, [b"BM"]),
    "ICO": (0, [b"\x00\x00\x01\x00"]),
    "PDF": (0, [b"%PDF"]),
    "TIFF": (0, [b"II*\x00", b"MM\x00*"]),
    "WEBP": RIFF,
    "AVIF": FTYP,
    "HEIC": FTYP,
    "HEIF": FTYP,
    "FLAC": (0, [b"fLaC"]),
    "OGG": OGG,
    "OPUS": OGG,
    "WAV": RIFF,
    "AVI": RIFF,
    "AIFF": (0, [b"FORM"]),
    "CAF": (0, [b"caff"]),
    "MP3": (0, [b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"]),
    "AAC": (0, [b"\xff\xf1", b"\xff\xf9"]),
    "M4A": FTYP,
    "MOV": FTYP,
    "MKV": MATROSKA,
    "MKA": MATROSKA,
    "WEBM": MATROSKA,
    "WMA": ASF,
    "WMV": ASF,
    "7Z": (0, [b"7z\xbc\xaf\x27\x1c"]),
    "TAR": (257, [b"ustar"]),
    "TAR.GZ": (0, [b"\x1f\x8b"]),
    "TGZ": (0, [b"\x1f\x8b"]),
    "TAR.BZ2": (0, [b"BZh"]),
    "TAR.XZ": (0, [b"\xfd7zXZ\x00"]),
    "ZIP": ZIP_LIKE,
    "EPUB": ZIP_LIKE,
    "ODT": ZIP_LIKE,
    "ODS": ZIP_LIKE,
    "DOCX": ZIP_LIKE,
    "XLSX": ZIP_LIKE,
}

CASES = [
    pytest.param(extension, target, id=f"{extension}-to-{target.lower()}")
    for extension in SAMPLE_MAKERS
    for target in shared_context().formats.get_available_formats(extension.upper())
]

AWKWARD_NAME_CASES = [
    pytest.param(extension, target, id=f"{extension}-to-{target.lower()}")
    for extension, target in [
        ("png", "JPEG"),
        ("wav", "MP3"),
        ("mp4", "MKV"),
        ("zip", "7Z"),
        ("zip", "TAR.GZ"),
        ("json", "CSV"),
        ("rtf", "PDF"),
    ]
]


@pytest.fixture(scope="session")
def libreoffice_works(tmp_path_factory: pytest.TempPathFactory) -> bool:
    """Tell whether LibreOffice can really convert a document here.

    Args:
        tmp_path_factory: Pytest factory for session-wide directories.

    Returns:
        bool: True when a canary conversion produced its output file.
    """
    if not shutil.which("libreoffice"):
        return False
    folder = tmp_path_factory.mktemp("libreoffice-canary")
    source = folder / "canary.rtf"
    source.write_text(r"{\rtf1\ansi canary\par}")
    try:
        subprocess.run(
            [
                "libreoffice",
                "--headless",
                "--convert-to",
                "txt:Text (encoded):UTF8",
                "--outdir",
                str(folder),
                str(source),
            ],
            capture_output=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return (folder / "canary.txt").exists()


def uses_libreoffice(converter: Converter) -> bool:
    """Tell whether any step of the converter's command runs LibreOffice.

    Args:
        converter: Converter whose command is inspected.

    Returns:
        bool: True when a step runs ``libreoffice``.
    """
    return any("libreoffice" in step.executables for step in converter.steps)


def imagemagick_cannot_write(converter: Converter, target: str) -> bool:
    """Tell whether ImageMagick is asked for a format it can only read here.

    ImageMagick warns about a missing encoder yet exits 0 and writes a PNG under
    the requested name, so such a conversion looks like a success.

    Args:
        converter: Converter whose command is inspected.
        target: Target format name.

    Returns:
        bool: True when the command runs ``convert`` and the format is read-only.
    """
    if not converter.steps or converter.steps[0].argv[:1] != ["convert"]:
        return False
    listing = subprocess.run(
        ["convert", "-list", "format"], capture_output=True, text=True, check=False
    ).stdout
    modes = {
        match.group(1): match.group(2)
        for match in re.finditer(
            r"^\s*([A-Z0-9]+)\*?\s+\S+\s+([r-][w-][+-])", listing, re.M
        )
    }

    return target in modes and modes[target][1] != "w"


def check_signature(target: str, output: Path) -> None:
    """Assert that the output starts like a file of the requested format.

    Args:
        target: Target format name.
        output: Converted file.
    """
    expectation: Optional[Tuple[int, List[bytes]]] = SIGNATURES.get(target)
    if expectation is None:
        return
    offset, candidates = expectation
    with output.open("rb") as stream:
        stream.seek(offset)
        head = stream.read(8)
    assert any(head.startswith(candidate) for candidate in candidates), head


def convert_sample(
    extension: str,
    target: str,
    folder: Path,
    libreoffice_ok: bool,
    context: AppContext,
    stem: str = "sample",
) -> Path:
    """Create a sample file, convert it with the real tools and return the result.

    Skips the test when the conversion cannot run on this machine.

    Args:
        extension: Source format, lower case.
        target: Target format.
        folder: Working directory of the test.
        libreoffice_ok: Result of the LibreOffice canary.
        stem: Name of the sample file without extension.

    Returns:
        Path: The converted file.
    """
    source_dir = folder / "in"
    output_dir = folder / "out"
    source_dir.mkdir(exist_ok=True)
    output_dir.mkdir(exist_ok=True)
    source = source_dir / f"{stem}.{extension}"
    SAMPLE_MAKERS[extension](source)

    converter = Converter(
        context,
        source,
        target,
        batch_mode=True,
        output_dir=output_dir,
        timeout_ms=CONVERSION_TIMEOUT_MS,
    )
    missing = converter.conversion_manager.validate_tools(converter.steps)
    if missing:
        pytest.skip(missing.splitlines()[0])
    if uses_libreoffice(converter) and not libreoffice_ok:
        pytest.skip("LibreOffice cannot convert documents on this machine")
    if imagemagick_cannot_write(converter, target):
        pytest.skip(f"ImageMagick has no encoder for {target} on this machine")

    succeeded = converter.convert()
    error = converter.get_last_error() or ""
    if not succeeded and "ModuleNotFoundError" in error:
        pytest.skip("a Python module used by the template is not installed")
    if not succeeded and "--pdf-engine" in error and "not found" in error:
        pytest.skip("the PDF engine pandoc needs is not installed")
    if not succeeded and "LaTeX Error: File" in error and "not found" in error:
        pytest.skip("the LaTeX install pandoc needs is incomplete")

    assert succeeded, error
    assert converter.target_file.exists()
    assert converter.target_file.stat().st_size > 0
    check_signature(target, converter.target_file)
    return converter.target_file


class TestShippedTemplates:
    """Every conversion offered for the sample formats, with real tools."""

    @pytest.mark.parametrize(("extension", "target"), CASES)
    def test_conversion_produces_a_file_of_the_target_format(
        self,
        extension: str,
        target: str,
        tmp_path: Path,
        libreoffice_works: bool,
        context: AppContext,
    ) -> None:
        """The template runs, succeeds and writes a plausible file."""
        convert_sample(extension, target, tmp_path, libreoffice_works, context)


class TestAwkwardNamesWithRealTools:
    """Names that need careful quoting survive real tools."""

    @pytest.mark.parametrize(
        "stem", list(END_TO_END_STEMS.values()), ids=list(END_TO_END_STEMS)
    )
    @pytest.mark.parametrize(("extension", "target"), AWKWARD_NAME_CASES)
    def test_conversion_of_an_awkward_file_name(
        self,
        extension: str,
        target: str,
        stem: str,
        tmp_path: Path,
        libreoffice_works: bool,
        context: AppContext,
    ) -> None:
        """The output carries the same awkward stem as the source."""
        output = convert_sample(
            extension, target, tmp_path, libreoffice_works, context, stem
        )

        assert output.name.startswith(f"{stem}.")
