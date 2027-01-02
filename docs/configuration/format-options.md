---
layout: default
title: Format Options
parent: Configuration
nav_order: 2
---

# Format Options
{: .no_toc }

Choose which formats are offered, in which order, and under which names.

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Format Aliases

Map file extension aliases to their canonical format names:

```json
"format_aliases": {
    "ALAC": "M4A",
    "DOC": "DOCX",
    "HTM": "HTML",
    "JPG": "JPEG",
    "MPG": "MPEG",
    "M4V": "MP4",
    "PPT": "PPTX",
    "TIF": "TIFF",
    "XLS": "XLSX",
    "YML": "YAML"
}
```

This ensures files with non-standard extensions are properly recognized and converted.

## Default Format Preferences

Customize the default target formats suggested for each format group:

```json
"default_formats": {
    "IMAGE": ["PNG", "JPEG"],
    "VIDEO": ["MP4", "MKV"],
    "AUDIO": ["MP3", "AAC"],
    "OFFICE": ["PDF", "DOCX"],
    "SPREADSHEET": ["XLSX", "CSV"],
    "PRESENTATION": ["PPTX", "PDF"],
    "MARKUP": ["HTML", "MD"],
    "DATA": ["JSON", "TXT"],
    "ARCHIVE": ["ZIP", "ISO"]
}
```

Example — prefer WEBP for images and WEBM for videos:
```json
{
    "default_formats": {
        "IMAGE": ["WEBP", "PNG"],
        "VIDEO": ["WEBM", "MP4"]
    }
}
```

## Output-Restricted Formats

Some formats cannot be used as conversion targets:

```json
"output_restricted_formats": [
    "ARW", "CR2", "DEB", "DMG", "DNG", "NEF", "ORF", "PEF", "RAF", "RAW", "RPM", "RW2", "SR2"
]
```

These formats can be converted **from** (used as source files) but cannot be converted **to** (won't appear in format selection).

To enable creation of a restricted format, define a [special rule]({% link configuration/special-rules.md %}) in your `user_settings.json`.

## Conversion Exclusions

Exclude specific conversion pairs that are unreliable or unsupported. No pair is excluded by default; this example hides EPUB → PDF:

```json
"conversion_exclusions": [
    {
        "from": "EPUB",
        "to": "PDF"
    }
]
```

Users can override excluded conversions by adding a special rule in `user_settings.json`.
