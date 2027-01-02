---
layout: default
title: Batch Conversion
parent: Usage
nav_order: 2
---

# Batch Conversion
{: .no_toc }

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Overview

Convert many files to the same format in one go.

## Workflow

1. **Pass multiple files** as arguments (or drop or pick them in the window)
   - Files can be from different format groups (images, videos, audio, documents, archives)
   - The target format dropdown will show only formats that are valid for all selected file groups
2. **Choose** the target format
   - Formats are displayed in alphabetical order
   - The dropdown comes pre-selected with default formats for each file group (configurable)
3. **Select output location**:
   - **Same directory**: Files are converted in place (for batches ≤5 files by default, configurable)
   - **Auto-create directory**: For batches larger than the threshold (more than 5 files by default), a "converted_files" folder is automatically created
4. **Monitor progress** through the batch conversion dialog
   - Shows current file being processed
   - Overall progress (e.g., "3 of 10 files")
5. **Review results**: Summary shows successful conversions and any errors

![Batch progress dialog]({% link assets/images/batch-progress.png %})

Files are converted one at a time. If one fails, the others are still converted, and the errors are listed at the end. You can cancel at any time; files that are already converted are kept.

## Example

Converting 50 HEIC photos to JPEG:

```bash
simplyconvertfile *.heic
```

Choose "JPEG" format → Files are automatically organized in a "converted_files" directory (configurable).

To convert a batch from a script, see [Command Line]({% link usage/command-line.md %}).

## Output Directory Settings

By default, when converting more than 5 files, SimplyConvertFile creates a `converted_files` directory in the source location. You can customize this in your `user_settings.json`:

```json
{
    "directory_creation_threshold": 3,
    "output_directory_name": "converted_files"
}
```

See [Configuration]({% link configuration/overview.md %}) for more details.
