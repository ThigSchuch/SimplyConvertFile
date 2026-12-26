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
import xml.etree.ElementTree as ET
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
LIBREOFFICE_SAMPLE_TIMEOUT_SECONDS = 180
ODD_VIDEO_SIZE = "63x61"
PDF_PAGES = 2
GIF_FRAMES = 3
GIF_SIZE = "30x30"
GIF_FIRST_SQUARE = "rectangle 2,2 8,8"
GIF_SECOND_SQUARE = "rectangle 20,20 26,26"
GIF_BACKGROUND_POINT = "1,1"
GIF_FIRST_SQUARE_CENTER = "5,5"
GIF_SECOND_SQUARE_CENTER = "23,23"
CHANNEL_HIGH = 0.9
CHANNEL_LOW = 0.1
SLIDES = 2
GRADIENT_LEFT_POINT = "6,30"
GRADIENT_RIGHT_POINT = "594,30"
GRADIENT_END_STRENGTH = 0.7

SEED_MARKDOWN = "# Title\n\nHello **world** with é.\n\n---\n\n# Second slide\n\nMore.\n"
JSON_SAMPLE = '{"name": "José", "a": 1, "b": [1, 2]}'
YAML_SAMPLE = "name: José\na: 1\nb: [1, 2]\n"
CSV_SAMPLE = "name,city\nJosé,São Paulo\n"
DOCBOOK_SAMPLE = (
    '<article xmlns="http://docbook.org/ns/docbook" version="5.0">'
    "<title>Título</title><para>Olá mundo</para></article>"
)
SVG_SAMPLE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">'
    '<defs><linearGradient id="g"><stop offset="0" stop-color="#e00"/>'
    '<stop offset="1" stop-color="#00e"/></linearGradient></defs>'
    '<rect width="200" height="100" fill="url(#g)"/></svg>'
)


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
    """Generate one second of audio with a cover picture using ffmpeg.

    Args:
        path: File to create.
    """
    require_tool("ffmpeg")
    cover = path.parent / "_cover.png"
    make_png(cover)
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=1",
            "-i",
            cover,
            "-map",
            "0:a",
            "-map",
            "1:v",
            "-codec:v",
            "mjpeg",
            "-disposition:v:0",
            "attached_pic",
            path,
        ],
        check=True,
    )


def make_odd_sized_avi(path: Path) -> None:
    """Generate one second of video whose width and height are odd.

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
            f"testsrc=duration=1:size={ODD_VIDEO_SIZE}:rate=5",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=1",
            "-shortest",
            "-codec:v",
            "mpeg4",
            path,
        ],
        check=True,
    )


def make_full_chroma_mkv(path: Path) -> None:
    """Generate one second of 4:4:4 H.264 video with sound.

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
            "-shortest",
            "-pix_fmt",
            "yuv444p",
            "-codec:v",
            "libx264",
            path,
        ],
        check=True,
    )


def make_pandoc_document(path: Path) -> None:
    """Render a small Markdown text to the format of the path with pandoc.

    Args:
        path: File to create, a DOCX or PPTX.
    """
    require_tool("pandoc")
    seed = path.parent / "_seed.md"
    seed.write_text(SEED_MARKDOWN, encoding="utf-8")
    subprocess.run(["pandoc", seed, "-o", path], check=True)


def make_with_libreoffice(
    seed_maker: Callable[[Path], None], seed_extension: str
) -> Callable[[Path], None]:
    """Build a maker that converts a generated seed file with LibreOffice.

    Args:
        seed_maker: Function writing the seed file.
        seed_extension: Extension of the seed file.

    Returns:
        Callable[[Path], None]: Function creating a file of the path's format.
    """

    def write(path: Path) -> None:
        require_tool("libreoffice")
        seed = path.parent / f"_seed.{seed_extension}"
        seed_maker(seed)
        converted_dir = path.parent / "_converted"
        subprocess.run(
            [
                "libreoffice",
                "--headless",
                "--convert-to",
                path.suffix[1:],
                "--outdir",
                str(converted_dir),
                str(seed),
            ],
            capture_output=True,
            timeout=LIBREOFFICE_SAMPLE_TIMEOUT_SECONDS,
            check=False,
        )
        converted = converted_dir / f"_seed{path.suffix}"
        if not converted.exists():
            pytest.skip(f"LibreOffice cannot create a {path.suffix} sample here")
        converted.replace(path)

    return write


def make_deb(path: Path) -> None:
    """Build a tiny Debian package with dpkg-deb.

    Args:
        path: File to create.
    """
    require_tool("dpkg-deb")
    package = path.parent / "_package"
    (package / "DEBIAN").mkdir(parents=True)
    (package / "usr" / "share" / "demo").mkdir(parents=True)
    (package / "DEBIAN" / "control").write_text(
        "Package: demo\nVersion: 1.0\nArchitecture: all\n"
        "Maintainer: B-Parts <b-parts@example.com>\nDescription: demo\n"
    )
    (package / "usr" / "share" / "demo" / "hello.txt").write_text("hello")
    subprocess.run(
        ["dpkg-deb", "--build", package, path], check=True, capture_output=True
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
    """Turn two generated PNGs into a two-page PDF with ImageMagick.

    Args:
        path: File to create.
    """
    require_tool("convert")
    seeds = [path.parent / f"_seed_{page}.png" for page in range(PDF_PAGES)]
    for seed in seeds:
        make_png(seed)
    subprocess.run(["convert", *seeds, path], check=True)


def make_animated_gif(path: Path) -> None:
    """Draw an animated GIF the way GIF encoders store it.

    The frames are a white square, then a red square at the top left and then one at
    the bottom right. After optimizing, the second and third frames only hold what
    changed, as in most GIFs found online.

    Args:
        path: File to create.
    """
    require_tool("convert")
    subprocess.run(
        [
            "convert",
            "-delay",
            "10",
            "-size",
            GIF_SIZE,
            "xc:white",
            "(",
            "-size",
            GIF_SIZE,
            "xc:white",
            "-fill",
            "red",
            "-draw",
            GIF_FIRST_SQUARE,
            ")",
            "(",
            "-size",
            GIF_SIZE,
            "xc:white",
            "-fill",
            "red",
            "-draw",
            GIF_SECOND_SQUARE,
            ")",
            "-layers",
            "optimize",
            path,
        ],
        check=True,
    )


def pixel_at(image: str, point: str) -> Tuple[float, float, float, float]:
    """Read the red, green, blue and alpha values of one pixel with ImageMagick.

    Args:
        image: Image path, optionally followed by a frame index such as ``[2]``.
        point: Position of the pixel as ``x,y``.

    Returns:
        Tuple[float, float, float, float]: Each value from 0 to 1, alpha 1 is opaque.
    """
    channels = ("r", "g", "b", "a")
    template = " ".join(f"%[fx:p{{{point}}}.{channel}]" for channel in channels)
    completed = subprocess.run(
        ["convert", image, "-format", template, "info:"],
        capture_output=True,
        text=True,
        check=True,
    )
    red, green, blue, alpha = (float(value) for value in completed.stdout.split())

    return red, green, blue, alpha


SAMPLE_MAKERS: Dict[str, Callable[[Path], None]] = {
    "png": make_png,
    "wav": make_wav,
    "mp3": make_mp3,
    "mp4": make_mp4,
    "zip": make_zip,
    "pdf": make_pdf,
    "gif": make_animated_gif,
    "json": make_text(JSON_SAMPLE),
    "csv": make_text(CSV_SAMPLE),
    "md": make_text("# Título\n\nSome text é.\n"),
    "txt": make_text("Olá, mundo\nsecond line\n"),
    "yaml": make_text(YAML_SAMPLE),
    "xml": make_text(DOCBOOK_SAMPLE),
    "html": make_text(
        "<html><head><title>T</title></head><body><p>text é</p></body></html>"
    ),
    "rtf": make_text(r"{\rtf1\ansi Hello world\par}"),
    "svg": make_text(SVG_SAMPLE),
    "docx": make_pandoc_document,
    "pptx": make_pandoc_document,
    "odp": make_with_libreoffice(make_pandoc_document, "pptx"),
    "xlsx": make_with_libreoffice(make_text(CSV_SAMPLE), "csv"),
    "ods": make_with_libreoffice(make_text(CSV_SAMPLE), "csv"),
    "deb": make_deb,
    "avi": make_odd_sized_avi,
    "mkv": make_full_chroma_mkv,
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
    produced = (
        sorted(converter.target_file.iterdir())
        if converter.target_file.is_dir()
        else [converter.target_file]
    )
    assert produced
    for produced_file in produced:
        assert produced_file.stat().st_size > 0
        check_signature(target, produced_file)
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


def probe_streams(path: Path, *entries: str) -> List[str]:
    """List the requested stream fields of a media file with ffprobe.

    Args:
        path: Media file.
        *entries: Stream fields, such as ``pix_fmt`` or ``codec_type``.

    Returns:
        List[str]: One comma separated line per stream.
    """
    require_tool("ffprobe")
    completed = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            f"stream={','.join(entries)}",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    return completed.stdout.split()


class TestShippedTemplateOutput:
    """The converted files hold what the source held, not only a valid signature."""

    def test_json_to_text_keeps_non_ascii_characters(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """Accents stay readable instead of becoming ``\\u00e9`` escapes."""
        output = convert_sample("json", "TXT", tmp_path, libreoffice_works, context)

        assert "José" in output.read_text(encoding="utf-8")

    def test_json_to_yaml_keeps_characters_and_key_order(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """The keys keep the order of the source and the accents are not escaped."""
        output = convert_sample("json", "YAML", tmp_path, libreoffice_works, context)

        content = output.read_text(encoding="utf-8")
        assert "name: José" in content
        assert content.index("name") < content.index("\na:") < content.index("\nb:")

    def test_json_to_xml_builds_one_element_per_key(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """The document is a tree of elements, not the Python repr of the data."""
        output = convert_sample("json", "XML", tmp_path, libreoffice_works, context)

        root = ET.parse(output).getroot()
        assert [child.tag for child in root] == ["name", "a", "b"]
        assert root.findtext("name") == "José"

    def test_docbook_xml_is_read_as_docbook(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """pandoc renders the DocBook text instead of showing the raw tags."""
        output = convert_sample("xml", "HTML", tmp_path, libreoffice_works, context)

        content = output.read_text(encoding="utf-8")
        assert "Olá mundo" in content
        assert "<article" not in content

    def test_plain_text_keeps_its_line_breaks(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """Two lines of a text file stay two lines in the HTML."""
        output = convert_sample("txt", "HTML", tmp_path, libreoffice_works, context)

        assert "Olá, mundo<br" in output.read_text(encoding="utf-8")

    def test_slides_to_markdown_keep_every_slide_apart(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """The text of each slide is there, with a rule between the slides."""
        output = convert_sample("pptx", "MD", tmp_path, libreoffice_works, context)

        content = output.read_text(encoding="utf-8")
        assert "Second slide" in content
        assert "---" in content

    def test_debian_package_becomes_an_archive_of_its_files(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """The archive holds the installed files, not the ``data.tar`` inside."""
        output = convert_sample("deb", "ZIP", tmp_path, libreoffice_works, context)

        with zipfile.ZipFile(output) as archive:
            assert "usr/share/demo/hello.txt" in archive.namelist()

    def test_video_with_full_chroma_becomes_a_player_friendly_mp4(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """A 4:4:4 source is written as 4:2:0, which every player decodes."""
        output = convert_sample("mkv", "MP4", tmp_path, libreoffice_works, context)

        assert probe_streams(output, "pix_fmt") == ["yuv420p"]

    def test_video_with_odd_dimensions_is_converted_to_even_ones(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """H.264 needs an even width and height, so the frame is trimmed."""
        output = convert_sample("avi", "MP4", tmp_path, libreoffice_works, context)

        width, height = (
            int(value)
            for value in probe_streams(output, "width", "height")[0].split(",")
        )
        assert width % 2 == 0
        assert height % 2 == 0

    def test_audio_conversion_keeps_the_cover_picture(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """The picture of an MP3 follows the audio into a FLAC file."""
        output = convert_sample("mp3", "FLAC", tmp_path, libreoffice_works, context)

        assert "video" in probe_streams(output, "codec_type")

    @pytest.mark.parametrize(
        ("extension", "target", "count"),
        [
            pytest.param("gif", "PNG", GIF_FRAMES, id="gif-frames-to-png"),
            pytest.param("gif", "JPEG", GIF_FRAMES, id="gif-frames-to-jpeg"),
            pytest.param("pdf", "PNG", PDF_PAGES, id="pdf-pages-to-png"),
            pytest.param("pdf", "JPEG", PDF_PAGES, id="pdf-pages-to-jpeg"),
            pytest.param("pptx", "PNG", SLIDES, id="pptx-slides-to-png"),
            pytest.param("odp", "PNG", SLIDES, id="odp-slides-to-png"),
        ],
    )
    def test_several_pages_are_written_to_a_folder_of_the_same_name(
        self,
        extension: str,
        target: str,
        count: int,
        tmp_path: Path,
        libreoffice_works: bool,
        context: AppContext,
    ) -> None:
        """The result is a folder named after the file, with one file per page."""
        output = convert_sample(extension, target, tmp_path, libreoffice_works, context)

        assert output.is_dir()
        assert output.name == "sample"
        assert len(list(output.iterdir())) == count
        assert not (output.parent / f"sample.{target.lower()}").exists()

    @pytest.mark.parametrize("target", ["PNG", "JPEG", "BMP", "TIFF"])
    def test_every_gif_frame_is_a_complete_picture(
        self,
        target: str,
        tmp_path: Path,
        libreoffice_works: bool,
        context: AppContext,
    ) -> None:
        """Frames after the first are not left with holes where nothing changed."""
        require_tool("convert")
        output = convert_sample("gif", target, tmp_path, libreoffice_works, context)
        if output.is_dir():
            frames = [str(frame) for frame in sorted(output.iterdir())]
        else:
            frames = [f"{output}[{index}]" for index in range(GIF_FRAMES)]
        assert len(frames) == GIF_FRAMES
        squares = [None, GIF_FIRST_SQUARE_CENTER, GIF_SECOND_SQUARE_CENTER]

        for frame, square_center in zip(frames, squares):
            red, green, blue, alpha = pixel_at(frame, GIF_BACKGROUND_POINT)
            assert min(red, green, blue) > CHANNEL_HIGH, frame
            assert alpha > CHANNEL_HIGH, frame
            if square_center is not None:
                red, green, blue, alpha = pixel_at(frame, square_center)
                assert red > CHANNEL_HIGH, frame
                assert max(green, blue) < CHANNEL_LOW, frame
                assert alpha > CHANNEL_HIGH, frame

        red, green, blue, _ = pixel_at(frames[-1], GIF_FIRST_SQUARE_CENTER)
        assert min(red, green, blue) > CHANNEL_HIGH, "earlier square must be gone"

    def test_svg_gradient_is_rendered(
        self, tmp_path: Path, libreoffice_works: bool, context: AppContext
    ) -> None:
        """The gradient fill runs from red to blue, as drawn."""
        require_tool("convert")
        output = convert_sample("svg", "PNG", tmp_path, libreoffice_works, context)

        completed = subprocess.run(
            [
                "convert",
                str(output),
                "-format",
                f"%[fx:p{{{GRADIENT_LEFT_POINT}}}.r] %[fx:p{{{GRADIENT_RIGHT_POINT}}}.b]",
                "info:",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        red_on_the_left, blue_on_the_right = (
            float(value) for value in completed.stdout.split()
        )
        assert red_on_the_left > GRADIENT_END_STRENGTH
        assert blue_on_the_right > GRADIENT_END_STRENGTH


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
