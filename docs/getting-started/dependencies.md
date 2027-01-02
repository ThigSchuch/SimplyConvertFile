---
layout: default
title: Dependencies
parent: Getting Started
nav_order: 2
---

# Dependencies
{: .no_toc }

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Core Requirements

- **[Python 3](https://www.python.org/)** — Core runtime (3.11 or higher)
- **[GTK 3](https://www.gtk.org/)** — User interface library
- **[GObject Introspection](https://gi.readthedocs.io/)** — Python bindings for GTK (`python3-gi` package)
- **`notify-send`** — Desktop notifications (`libnotify-bin` package)

## Format-Specific Tools

Install only the tools you need for your desired conversion types.

### Image Conversions

- **[ImageMagick](https://imagemagick.org/)** (`convert` command)
  - Handles most image format conversions
  - Required for: JPEG, PNG, WEBP, AVIF, BMP, TIFF, ICO, GIF
  - Installation: `sudo apt install imagemagick`

- **[librsvg](https://wiki.gnome.org/Projects/LibRsvg)** (`rsvg-convert` command, optional)
  - Renders SVG to PNG and JPEG, with gradients, clipping and text that ImageMagick's built-in renderer drops
  - Installation: `sudo apt install librsvg2-bin`

- **[libheif](https://github.com/strukturag/libheif)** (`heif-enc` command, optional)
  - Required for: HEIC and HEIF output
  - Installation: `sudo apt install libheif-examples`
  - It also needs an HEVC encoder: on recent Debian and Ubuntu install `libheif-plugin-x265`

### Audio & Video Conversions

- **[FFmpeg](https://ffmpeg.org/)**
  - Comprehensive multimedia framework
  - Required for: All audio and video conversions, GIF to video, video to audio extraction
  - Installation: `sudo apt install ffmpeg`
  - Supports hardware acceleration for faster conversions

### Document Conversions

- **[LibreOffice](https://www.libreoffice.org/)** (headless mode)
  - Converts office documents: DOC, DOCX, ODT, XLS, XLSX, PPT, PPTX → PDF
  - Also converts PDF to DOCX, ODT and RTF through the Writer import filter
  - Needs the `libreoffice-writer`, `libreoffice-calc` and `libreoffice-impress` components, not only the core package
  - Installation: `sudo apt install libreoffice`

- **[Pandoc](https://pandoc.org/)** (optional)
  - Extended document format support: Markdown, HTML, RTF, EPUB
  - Installation: `sudo apt install pandoc`
  - For PDF output from Markdown, XML and TXT: also install `texlive-latex-recommended` (provides `pdflatex`)

- **[WeasyPrint](https://weasyprint.org/)** (optional)
  - Required for: HTML to PDF
  - Installation: `sudo apt install weasyprint`

- **[Calibre](https://calibre-ebook.com/)** (optional)
  - Advanced ebook format support: EPUB, MOBI conversions
  - Required for: `ebook-convert` command used in special conversion rules
  - Installation: `sudo apt install calibre`

- **[Poppler Utils](https://poppler.freedesktop.org/)** (optional)
  - PDF processing tools: `pdftotext`, `pdftohtml`
  - Required for: PDF to text and PDF to HTML conversions, and for presentations to TXT, MD, DOCX and ODT
  - Installation: `sudo apt install poppler-utils`

### Data Conversions

- **Python modules** (optional)
  - YAML conversions (JSON, CSV, XML, HTML, Markdown ↔ YAML): `sudo apt install python3-yaml`
  - HTML to YAML: `sudo apt install python3-bs4`

### Archive Operations

- **[7-Zip](https://www.7-zip.org/)** (`p7zip` package)
  - Handles most archive formats
  - Required for: 7Z, RAR extraction, cross-format archive conversions
  - Installation: `sudo apt install p7zip-full`

- **[RAR](http://www.rarlab.com/)** (optional)
  - RAR archive extraction and creation
  - Installation: `sudo apt install rar`

- **[Genisoimage](https://wiki.debian.org/genisoimage)** (optional)
  - ISO image creation from files and directories
  - Installation: `sudo apt install genisoimage`

- **RPM tools** (optional)
  - RPM package extraction: `rpm2cpio`, `cpio`
  - Installation: `sudo apt install rpm2cpio cpio`

- **dpkg** (optional)
  - DEB package extraction: `dpkg-deb`
  - Installation: `sudo apt install dpkg` (already present on Debian-based systems)

- **Advanced compression tools** (optional)
  - LZOP: `sudo apt install lzop`
  - XZ Utils: `sudo apt install xz-utils`

- **Standard archive tools** (usually pre-installed)
  - `zip`/`unzip` for ZIP files
  - `tar` for TAR archives
  - `gzip`, `bzip2`, `xz` for compression

## Quick Install Commands

### Debian / Ubuntu / Linux Mint

```bash
# Install all dependencies
sudo apt install imagemagick ffmpeg libreoffice pandoc texlive-latex-recommended weasyprint librsvg2-bin libheif-examples calibre poppler-utils python3-yaml python3-bs4 p7zip-full rar genisoimage rpm2cpio cpio lzop xz-utils zip

# Minimal install (images and basic conversions only)
sudo apt install imagemagick ffmpeg

# For Python/GTK dependencies (if not present)
sudo apt install python3 python3-gi gir1.2-gtk-3.0 libnotify-bin
```

### Fedora / RHEL

```bash
sudo dnf install ImageMagick ffmpeg libreoffice pandoc calibre poppler-utils weasyprint librsvg2-tools libheif-tools dpkg p7zip rpm cpio lzop xz
```

### Arch Linux

```bash
sudo pacman -S imagemagick ffmpeg libreoffice-fresh pandoc calibre poppler python-weasyprint librsvg libheif dpkg p7zip rpm-tools cpio lzop xz
```

## Dependency Management

The application includes intelligent dependency detection and installation guidance:

**Automatic Package Manager Detection**
: Supports `apt`, `dnf`, `yum`, `pacman`, `zypper`, `emerge`, `apk`, `flatpak`, `snap`. Automatically detects your system's package manager and falls back to manual installation instructions.

**Cross-Distribution Package Mapping**
: Package names vary by distribution (e.g., `p7zip-full` on Ubuntu vs `p7zip` on Fedora). Automatic package name resolution for your specific distribution. Flatpak/Snap support for sandboxed environments.

**Dependency Verification**
: Pre-conversion tool availability checks with detailed error messages and installation commands. Clipboard integration for easy command copying.
