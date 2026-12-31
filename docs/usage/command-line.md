---
layout: default
title: Command Line
parent: Usage
nav_order: 4
---

# Command Line
{: .no_toc }

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Converting Without Windows

```bash
simplyconvertfile --to webp *.png
```

With `--to`, no window, dialog or progress bar is shown and no notifications are sent, so it works in scripts and without a display. The format name is not case sensitive.

## Output

Each converted file is printed to standard output:

```
/home/user/photo.png -> /home/user/photo.webp
```

Failures, including missing tools, go to standard error.

Files are saved as they are from the window: existing files are never overwritten, and batches larger than `directory_creation_threshold` go into their own folder.

Input files may be of different types. A file that can't be converted to the target format fails on its own, and the others are still converted.

## Exit Codes

| Code | Meaning |
|:-----|:--------|
| `0` | Every file was converted |
| `1` | At least one file failed, or the run was interrupted |
| `2` | Wrong usage, such as `--to` without files |

Press `Ctrl+C` to stop. The unfinished output is removed. Closing the terminal stops the run too, unless it was started with `nohup`.

## Dangerous Commands

A command flagged as dangerous is always refused, even with `allow_dangerous_commands` enabled, because nobody can confirm it. The error message may still mention that option.

## Cron Example

Convert the PNG files of a folder every night at 2:00:

```cron
0 2 * * * simplyconvertfile --to webp /home/user/Pictures/inbox/*.png >> /home/user/convert.log 2>&1
```

The source files stay where they are, so each run converts them again under new names. Move them away afterwards if you don't want that.
