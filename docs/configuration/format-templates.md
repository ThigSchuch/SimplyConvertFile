---
layout: default
title: Format Templates
parent: Configuration
nav_order: 2
---

# Format Templates
{: .no_toc }

Customize conversion commands and quality settings for each format group.

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## How Format Rules Work

Each format group has a rules section with two parts:

- **`by_target`** — Specific commands for a particular target format (takes precedence)
- **`default`** — Fallback command used when no specific command exists

```json
"image_rules": {
    "by_target": {
        "JPEG": "convert '{input}' -auto-orient -quality 90 -sampling-factor 4:2:0 '{output}'",
        "PNG": "convert '{input}' -auto-orient -define png:compression-level=9 '{output}'",
        "WEBP": "convert '{input}' -auto-orient -quality 90 -define webp:method=6 '{output}'"
    },
    "default": "convert '{input}' -auto-orient '{output}'"
}
```

## Image Rules

```json
"image_rules": {
    "by_target": {
        "JPEG": "convert '{input}' -auto-orient -quality 90 -sampling-factor 4:2:0 '{output}'",
        "PNG": "convert '{input}' -auto-orient -define png:compression-level=9 '{output}'",
        "WEBP": "convert '{input}' -auto-orient -quality 90 -define webp:method=6 '{output}'"
    },
    "default": "convert '{input}' -auto-orient '{output}'"
}
```

**Adjustable parameters:**
- `-auto-orient` — Applies the rotation stored in the photo's EXIF data
- `-quality 90` — JPEG and WEBP quality (1—100, higher = better)
- `-sampling-factor 4:2:0` — JPEG chroma subsampling
- `-define png:compression-level=9` — PNG compression (0—9, higher = smaller file)
- `-define webp:method=6` — WEBP effort (0—6, higher = smaller file, slower)

## Audio Rules

```json
"audio_rules": {
    "by_target": {
        "MP3": "ffmpeg -i '{input}' -map 0:a -map_metadata 0 -codec:a libmp3lame -q:a 0 -id3v2_version 3 '{output}'",
        "FLAC": "ffmpeg -i '{input}' -map 0:a -map_metadata 0 -codec:a flac -compression_level 8 '{output}'",
        "AAC": "ffmpeg -i '{input}' -map 0:a -map_metadata 0 -codec:a aac -b:a 256k -ar 48000 '{output}'"
    },
    "default": "ffmpeg -i '{input}' -map 0:a -map_metadata 0 -q:a 0 '{output}'"
}
```

**Adjustable parameters:**
- `-map 0:a -map_metadata 0` — Keeps only the audio streams and copies the tags
- `-b:a 256k` — Bitrate (128k, 192k, 256k, 320k)
- `-q:a 0` — Variable-bitrate quality for MP3 (0—9, lower = better)
- `-compression_level 8` — FLAC compression (0—12, higher = smaller file, slower)

## Video Rules

```json
"video_rules": {
    "by_target": {
        "MP4": "ffmpeg -i '{input}' -codec:v libx264 -crf 20 -preset medium -codec:a aac -b:a 192k -movflags +faststart '{output}'",
        "MKV": "ffmpeg -i '{input}' -codec:v libx265 -crf 23 -preset medium -codec:a aac -b:a 192k '{output}'"
    },
    "default": "ffmpeg -i '{input}' -codec:v libx264 -crf 23 -preset medium -codec:a aac -b:a 192k '{output}'"
}
```

**Quality parameters:**
- `-crf 20` — Constant Rate Factor (18—28, lower = better quality, larger file)
- `-codec:v libx264` — Video codec (libx264, libx265, libvpx-vp9)
- `-preset medium` — Encoding speed versus file size (`ultrafast` to `veryslow`)
- `-codec:a aac -b:a 192k` — Audio codec and bitrate

## Example Customizations

Put your changes in `user_settings.json` under the matching rules section. Only the entries you list are overridden:

```json
{
    "image_rules": {
        "by_target": {
            "JPEG": "convert '{input}' -auto-orient -quality 95 -sampling-factor 4:2:0 -strip '{output}'"
        }
    }
}
```

The examples below show just the `by_target` entries.

**High-Quality JPEG Conversion:**
```json
"JPEG": "convert '{input}' -auto-orient -quality 95 -sampling-factor 4:2:0 -strip '{output}'"
```

**Web-Optimized PNG:**
```json
"PNG": "convert '{input}' -auto-orient -depth 8 -colors 256 -strip '{output}'"
```

**High-Quality MP3:**
```json
"MP3": "ffmpeg -i '{input}' -map 0:a -map_metadata 0 -codec:a libmp3lame -b:a 320k -id3v2_version 3 '{output}'"
```

**Fast Video Encoding (lower quality):**
```json
"MP4": "ffmpeg -i '{input}' -codec:v libx264 -preset ultrafast -crf 28 -codec:a aac -b:a 128k -movflags +faststart '{output}'"
```
