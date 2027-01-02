# SimplyConvertFile

A GTK 3 front end that converts files on Linux with the command-line tools installed on your system, such as FFmpeg, ImageMagick, LibreOffice and Pandoc. It picks the right tool for each file, runs it, and shows progress and errors. Supports images, videos, audio, documents, spreadsheets, presentations, markup, data formats, and archives.

Originally developed as a [Nemo file manager action](https://github.com/linuxmint/cinnamon-spices-actions) (`convert-file@thigschuch`), now available as a **standalone Linux application**.

> **📖 Full documentation: [thigschuch.github.io/SimplyConvertFile](https://thigschuch.github.io/SimplyConvertFile)**

## Key Features

- **Single & Batch Conversion** — Convert one file or hundreds at once with intelligent grouping
- **Smart Format Detection** — Automatically detects file types and suggests appropriate targets
- **Drag and Drop Window** — Launch without arguments to drop or pick files, or with `--pick` to go straight to the file picker
- **Settings Form** — Edit preferences, notifications and custom rules without touching JSON
- **Command Line Mode** — Convert with `--to` in scripts and cron jobs, with no windows
- **Open With** — Offered by file managers for supported file types
- **Real-time Progress Tracking** — Visual progress bars with cancellation support
- **Custom Conversion Rules** — Define your own templates with specific quality settings
- **Desktop Notifications** — Configurable notification system with granular control
- **Cross-Format Conversion** — Special rules for converting between format groups
- **Internationalization** — Translations for 18 languages
- **Usage-Based Suggestions** — Remembers your most-used conversions

## Quick Install

### Via APT repository (recommended — auto-updates)

```bash
curl -fsSL https://thigschuch.github.io/SimplyConvertFile/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/simplyconvertfile.gpg
echo "deb [signed-by=/usr/share/keyrings/simplyconvertfile.gpg] https://thigschuch.github.io/SimplyConvertFile/ stable main" | sudo tee /etc/apt/sources.list.d/simplyconvertfile.list
sudo apt update && sudo apt install simplyconvertfile
```

### Via .deb package

Download and install the latest `.deb` release directly from the terminal:

```bash
# Download the latest release
wget -O /tmp/simplyconvertfile.deb \
  "$(curl -s https://api.github.com/repos/ThigSchuch/SimplyConvertFile/releases/latest \
  | grep -o '"browser_download_url": "[^"]*\.deb"' \
  | cut -d'"' -f4)"

# Install it
sudo dpkg -i /tmp/simplyconvertfile.deb
sudo apt-get install -f
```

Or download manually from the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases) and install:

```bash
sudo dpkg -i simplyconvertfile_*.deb
sudo apt-get install -f  # install dependencies if needed
```

### Via .rpm package or AppImage

Every release also ships an `.rpm` package and an AppImage on the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases). See the [installation guide](https://thigschuch.github.io/SimplyConvertFile/getting-started/installation) for the commands.

### Via pip

```bash
git clone https://github.com/ThigSchuch/SimplyConvertFile.git
cd SimplyConvertFile
pip install .
```

See the [full installation guide](https://thigschuch.github.io/SimplyConvertFile/getting-started/installation) for all methods.

## Usage

```bash
# Open the drag and drop window
simplyconvertfile

# Open the file picker directly
simplyconvertfile --pick

# Open the settings editor
simplyconvertfile --settings

# Convert a single file
simplyconvertfile document.pdf

# Batch convert
simplyconvertfile *.heic

# Convert without any window
simplyconvertfile --to webp *.png

# Show help and usage information
simplyconvertfile --help

# Show version information
simplyconvertfile --version
```

See the [usage guide](https://thigschuch.github.io/SimplyConvertFile/usage/single-conversion) for details.

## Supported Formats

**Images:** AVIF, BMP, CR2, GIF, HEIC, HEIF, ICO, JPEG, JPG, PNG, RAW, SVG, TIF, TIFF, WEBP  
**Audio:** AAC, AC3, AIFF, ALAC, CAF, FLAC, M4A, MKA, MP3, OGG, OPUS, WAV, WMA  
**Video:** AVI, M4V, MKV, MOV, MP4, MPEG, MPG, MTS, TS, WEBM, WMV  
**Documents:** DOC, DOCX, EPUB, MOBI, ODT, PDF, RTF  
**Spreadsheets:** CSV, ODS, XLS, XLSX  
**Presentations:** ODP, PPT, PPTX  
**Markup:** HTM, HTML, MD, XML  
**Data:** JSON, TXT, YAML, YML  
**Archives:** 7Z, DEB, DMG, ISO, RAR, RPM, TAR, TAR.BZ2, TAR.GZ, TAR.LZMA, TAR.LZO, TAR.XZ, TGZ, ZIP

See the [full format list](https://thigschuch.github.io/SimplyConvertFile/formats) with common conversions.

## Documentation

| Topic | Link |
|-------|------|
| Installation | [Getting Started](https://thigschuch.github.io/SimplyConvertFile/getting-started/installation) |
| Dependencies | [Required Tools](https://thigschuch.github.io/SimplyConvertFile/getting-started/dependencies) |
| Usage Guide | [Single](https://thigschuch.github.io/SimplyConvertFile/usage/single-conversion) · [Batch](https://thigschuch.github.io/SimplyConvertFile/usage/batch-conversion) · [Shortcuts](https://thigschuch.github.io/SimplyConvertFile/usage/keyboard-shortcuts) · [Command Line](https://thigschuch.github.io/SimplyConvertFile/usage/command-line) |
| Configuration | [Overview](https://thigschuch.github.io/SimplyConvertFile/configuration/overview) · [Templates](https://thigschuch.github.io/SimplyConvertFile/configuration/format-templates) · [Notifications](https://thigschuch.github.io/SimplyConvertFile/configuration/notifications) |
| Reference | [Troubleshooting](https://thigschuch.github.io/SimplyConvertFile/reference/troubleshooting) · [FAQ](https://thigschuch.github.io/SimplyConvertFile/reference/faq) · [Performance](https://thigschuch.github.io/SimplyConvertFile/reference/performance) |
| Contributing | [Development](https://thigschuch.github.io/SimplyConvertFile/contributing/development) · [Translations](https://thigschuch.github.io/SimplyConvertFile/contributing/translations) |
| Architecture | [Project Structure](https://thigschuch.github.io/SimplyConvertFile/architecture) |

## License

GPL-3.0-or-later

## Author

**thigschuch**
