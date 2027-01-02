---
layout: default
title: Home
nav_order: 1
permalink: /
---

# SimplyConvertFile
{: .fs-9 }

A GTK 3 front end that converts files on Linux with the command-line tools installed on your system.
{: .fs-6 .fw-300 }

[Get Started]({% link getting-started/installation.md %}){: .btn .btn-primary .fs-5 .mb-4 .mb-md-0 .mr-2 }
[View on GitHub](https://github.com/ThigSchuch/SimplyConvertFile){: .btn .fs-5 .mb-4 .mb-md-0 }

![Start window with a list of files to convert]({% link assets/images/start-window.png %})

---

## Overview

SimplyConvertFile supports images, videos, audio, documents, spreadsheets, presentations, markup, data formats, and archives. It has no conversion engine of its own: for each file it runs a command template (editable in your settings) with a tool installed on your system, such as FFmpeg, ImageMagick, LibreOffice or Pandoc. Install only the [tools]({% link getting-started/dependencies.md %}) for the conversions you need.

Originally developed as a [Nemo file manager action](https://github.com/linuxmint/cinnamon-spices-actions) (`convert-file@thigschuch`), now available as a **standalone Linux application**.

Whether you need to convert a single image to a different format or batch-process hundreds of media files, SimplyConvertFile handles it efficiently with real-time progress tracking and detailed error reporting.

## Key Features

- **Single & Batch Conversion** — Convert one file or hundreds at once
- **Smart Format Detection** — Automatically detects file types and suggests contextually appropriate target formats
- **Drag and Drop Window** — Launch without arguments to drop or pick files
- **Settings Form** — Edit preferences, notifications and custom rules without touching JSON
- **Command Line Mode** — Convert with `--to` in scripts and cron jobs, with no windows
- **Real-time Progress Tracking** — Visual progress bars with detailed status information and cancellation support
- **Comprehensive Error Handling** — Detailed error reporting with expandable details, copy-to-clipboard, and GitHub issue reporting
- **Custom Conversion Rules** — Define your own conversion templates with specific quality settings
- **Desktop Notifications** — Configurable notification system with granular control over events
- **Cross-Format Conversion** — Special rules for converting between format groups (e.g., video to audio, GIF to video)
- **Internationalization** — Full gettext support with translations for 18 languages
- **Usage-Based Suggestions** — Remembers your most-used conversions and pre-selects preferred formats

## Quick Install

```bash
# Via APT repository (recommended — auto-updates)
curl -fsSL https://thigschuch.github.io/SimplyConvertFile/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/simplyconvertfile.gpg
echo "deb [signed-by=/usr/share/keyrings/simplyconvertfile.gpg] https://thigschuch.github.io/SimplyConvertFile/ stable main" | sudo tee /etc/apt/sources.list.d/simplyconvertfile.list
sudo apt update && sudo apt install simplyconvertfile
```

See [Installation]({% link getting-started/installation.md %}) for all install methods.

## Quick Start

```bash
# Open the drag and drop window
simplyconvertfile

# Convert a file
simplyconvertfile document.pdf

# Batch convert
simplyconvertfile *.heic

# Convert without any window
simplyconvertfile --to webp *.png
```

See [Usage]({% link usage/single-conversion.md %}) for detailed guides.
