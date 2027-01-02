---
layout: default
title: Overview
parent: Configuration
nav_order: 1
---

# Configuration Overview
{: .no_toc }

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Settings Files

Settings are stored in `~/.config/simplyconvertfile/`:

| File | Purpose |
|:-----|:--------|
| `settings.json` | Conversion command templates (auto-updated from defaults, **read-only**) |
| `user_settings.json` | Your customizations (override defaults, persists across updates) |
| `usage_stats.json` | Conversion history for smart format suggestions |
| `DEBUG` | Create this file to enable debug logging to stdout |

{: .warning }
> The main `settings.json` file gets overwritten during application updates. Any changes you make to it will be lost. For customizations, always edit `user_settings.json`.

## Editing Your Settings

### Settings Window

Run `simplyconvertfile`, open the three dots menu and choose **Settings**, or run `simplyconvertfile --settings`. The form has four tabs:

| Tab | Settings |
|:----|:---------|
| **General** | Updates, output folder, format preselection, canonical names, dangerous commands |
| **Notifications** | The master switch and each event |
| **Default formats** | The preferred formats of each group, separated by commas |
| **Custom rules** | Your own [special rules]({% link configuration/special-rules.md %}) |

![General tab of the settings]({% link assets/images/settings-general.png %})

- **Save** validates the values and applies them right away. Invalid values show an error and nothing is written.
- Only the fields you change are written. A value the app couldn't use is removed from the file.
- **Reset to default** fills the form with the shipped defaults and removes your custom rules. Nothing is written until you save.
- Settings without a field, such as format aliases, exclusions and temporary files, are kept as they are. Edit the file to change them.
- If the file can't be read, **Save** stays disabled until you reset, so it isn't overwritten by accident.

{: .note }
> Your default formats are added in front of the shipped ones. You can reorder or add formats, but removing a shipped one has no effect.

### Editing the File

```bash
nano ~/.config/simplyconvertfile/user_settings.json
```

Changes take effect immediately on the next conversion. No restart needed.

## How Overrides Work

User settings in `user_settings.json` are merged with the defaults from `settings.json`. You only need to include the settings you want to change:

```json
{
    "directory_creation_threshold": 3,
    "use_canonical_formats": false,
    "notifications": {
        "enabled": true,
        "on_batch_step_success": false
    },
    "default_formats": {
        "IMAGE": ["WEBP", "PNG"]
    }
}
```

## Command Priority

When determining which command to use for a conversion, the system follows this priority (highest to lowest):

1. Your [special rules]({% link configuration/special-rules.md %})
2. The special rules that come with the app
3. The `by_target` entry for the target format, yours if you changed it
4. The `default` command of the format group

If a change to a [format template]({% link configuration/format-templates.md %}) has no effect, a special rule that comes with the app probably handles that conversion. Add your own special rule for it instead.

## Available Placeholders

Use these placeholders in custom conversion commands:

| Placeholder | Description |
|:------------|:------------|
| `{input}` | Source file path |
| `{output}` | Destination file path |
| `{output_dir}` | Output directory path |
| `{temp_file}` | Temporary file path (for multi-step conversions) |
| `{temp_dir}` | Temporary directory path (for document conversions) |
| `{input_name}` | Input filename with extension |
| `{input_stem}` | Input filename without extension |
| `{format}` | Target format in lowercase (e.g. `pdf`) |

## General Options

### Format Display

```json
"use_canonical_formats": true
```

Controls whether to show format aliases (JPG/JPEG) or only canonical names. When `true`, only shows "JPEG" instead of both "JPG" and "JPEG".

### Usage-Based Format Preselection

```json
"preselect_format_by_usage": true
```

Enabled by default. When enabled, the format selection dialog will pre-select the target format you use most frequently for each source format, based on your conversion history.

How it works:
- Tracks every conversion you perform (e.g., JPEG → PNG, JPEG → WEBP)
- Stores usage statistics in `~/.config/simplyconvertfile/usage_stats.json`
- Pre-selects the most frequently used target format
- Falls back to default formats if no history exists

{: .note }
> All tracking data stays local in your home directory and is never transmitted anywhere.

### Batch Processing

```json
"directory_creation_threshold": 5,
"output_directory_name": "converted_files"
```

| Option | Description |
|:-------|:------------|
| `directory_creation_threshold` | Batches with more files than this get their own output directory; smaller batches are converted next to the source files |
| `output_directory_name` | Default name for auto-created output directories |

### Temporary Files

```json
"temporary": {
    "directory": "/tmp",
    "directory_prefix": "convert_file_",
    "file_suffix": ".tmp",
    "file_prefix": "convert_file_"
}
```

### Settings Updates

```json
"auto_update_settings": true,
"settings_check_interval_days": 7
```

| Option | Description |
|:-------|:------------|
| `auto_update_settings` | Checks GitHub Pages for a newer `settings.json` and replaces your copy in `~/.config/simplyconvertfile/` when the remote version is newer. Your `user_settings.json` is never touched |
| `settings_check_interval_days` | Minimum number of days between checks |
