---
layout: default
title: Single File Conversion
parent: Usage
nav_order: 1
---

# Single File Conversion
{: .no_toc }

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Launching

### Window

```bash
simplyconvertfile
```

Opens a window where you collect the files to convert:

![Start window with a list of files]({% link assets/images/start-window.png %})

- **Drag and drop** files onto the window, from as many folders as you like
- **Add files** opens the file picker
- The button on each row removes that file
- **Convert** closes the window and continues with the format selection

Folders and unsupported files are skipped, and the window shows how many.

The three dots menu has [Settings]({% link configuration/overview.md %}) and **About**.

To skip the window and open the file picker directly, run:

```bash
simplyconvertfile --pick
```

The entry in your application menu also has **Choose files…** and **Settings** actions, usually under right-click. **Settings** opens only the settings editor, as does `simplyconvertfile --settings`.

### File Arguments

```bash
# Convert a single file
simplyconvertfile document.pdf

# Can also run as a Python module
python -m simplyconvertfile video.mp4

# Show help and usage information
simplyconvertfile --help

# Show version information
simplyconvertfile --version
```

To convert without any window, see [Command Line]({% link usage/command-line.md %}).

## Conversion Workflow

1. **Launch** SimplyConvertFile with a file argument, or add files in the window
2. **Choose** your desired output format from the dropdown list
   - Formats are displayed in alphabetical order
   - The dropdown comes pre-selected with default formats for each file group (configurable)
3. **Click** "Start" and wait for the progress dialog
4. The converted file will appear in the **same directory** with the new extension

![Format selection dialog]({% link assets/images/format-dialog.png %})

Existing files are never overwritten. If `photo.jpeg` is already there, the new file is called `photo (1).jpeg`.

### Example

Converting `photo.heic` to JPEG:

```bash
simplyconvertfile photo.heic
```

Select "JPEG" → Start → Result: `photo.jpeg` created in the same folder.

### Files With Several Pages

Converting a file with several pages or frames to an image format, such as a PDF to JPEG, creates one image per page. They go into a folder named after the file: `report.pdf` becomes `report/report-0.jpeg`, `report/report-1.jpeg` and so on.

## Cross-Format Conversions

SimplyConvertFile supports conversions between different format groups:

- **Extract audio from video**: Select MP4/AVI → Convert to MP3/FLAC
- **Animated GIF to video**: Select GIF → Convert to MP4/WEBM
- **Document to PDF**: Select DOC/DOCX/ODT → Convert to PDF
- **Images to PDF**: Convert images into PDF documents

## Error Recovery

If a conversion fails:

**A tool is missing:** the window lists the steps to install it, with the command for your system.

![Window that explains how to install LibreOffice]({% link assets/images/missing-tool.png %})

**The conversion failed:** the window shows what the tool reported. **Technical details** has the full output and the command.

![Window that explains a failed conversion]({% link assets/images/conversion-error.png %})

See [Troubleshooting]({% link reference/troubleshooting.md %}) for common problems.

## Cancel Anytime

Click the "Cancel" button during conversion to safely stop the process. Files are properly cleaned up with no corruption.
