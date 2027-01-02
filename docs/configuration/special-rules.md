---
layout: default
title: Special Rules
parent: Configuration
nav_order: 4
---

# Special Conversion Rules
{: .no_toc }

Define custom multi-step conversions or unusual format pairs.

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Overview

Special rules define conversions that require custom handling, typically cross-format conversions (e.g., GIF to video) or multi-step processes.

{: .note }
> Since special rules can contain any command templates, virtually any conversion is possible. You can create custom rules for proprietary tools, specialized converters, or even chain multiple commands together.

## Adding a Rule From the Settings Window

In **Settings**, open the **Custom rules** tab and click **Add rule**. Fill in the source format, the target format, the command (one per line for multi-step conversions) and, if needed, the temporary file suffix.

Commands use [placeholders]({% link configuration/overview.md %}#available-placeholders) such as `{input}` and `{output}`.

## Examples

### GIF to MP4

```json
"special_rules": [
    {
        "from": "GIF",
        "to": "MP4",
        "command": [
            "ffmpeg -i '{input}' -movflags faststart -pix_fmt yuv420p -vf 'scale=trunc(iw/2)*2:trunc(ih/2)*2' '{output}'"
        ]
    }
]
```

### MP4 to GIF (multi-step with palette generation)

```json
{
    "from": "MP4",
    "to": "GIF",
    "command": [
        "ffmpeg -i '{input}' -vf 'fps=10,scale=320:-1:flags=lanczos,palettegen=stats_mode=diff' -y '{temp_file}'",
        "ffmpeg -i '{input}' -i '{temp_file}' -filter_complex 'fps=10,scale=320:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5' -y '{output}'"
    ],
    "temp_file_suffix": ".png"
}
```

To change aliases, default formats or exclusions, see [Format Options]({% link configuration/format-options.md %}).
