---
layout: default
title: Changelog
parent: About
nav_order: 1
---

# Changelog

---

## Version 2.2.0 (Latest)

- **New** — Running without arguments opens a drag and drop window
- **New** — `--pick` opens the file picker directly
- **New** — The application menu entry offers **Choose files…** and **Settings** (`--settings`)
- **New** — Settings form with **Reset to default**, and an About dialog
- **New** — `--to` converts from the command line with no windows
- **New** — Every window works with the keyboard alone: the focused control is outlined, Ctrl+W and Ctrl+Q close windows, and typing jumps to a format
- **New** — The missing tool window lists the steps to install it, and the conversion error window shows what went wrong, with the full output and command under **Technical details**
- **New** — The AppImage can be updated with AppImageUpdate, downloading only what changed
- **Changed** — Enter presses the focused button, and the progress dialog opens with nothing focused
- **Faster** — GTK is only loaded when a window is needed, and long batches have less overhead per file
- **Translations** — The new window, form, error and command line messages are translated

## Version 2.1.0

- **Faster** — Each conversion no longer waits on a polling delay, and progress dialogs close as soon as the work ends (a batch of 40 small images went from 4.1 s to 0.5 s, a single small file from 106 ms to 12 ms). The batch dialog no longer freezes the window in 100 ms slices, and startup is about 10 ms faster
- **Fixed** — 105 bugs found by the new automated test suite
- **New** — Settings files are validated against a schema when they are loaded
- **New** — Files whose format is only handled by special conversion rules are accepted as sources
- **New** — Debug log lines carry a millisecond timestamp
- **Changed** — Conversion commands run as argument lists instead of shell strings
- **Changed** — Requires Python 3.11 or newer
- **Translations** — All 17 translations are complete, including the file validation and corrupted user settings messages
- **Build** — The AppImage builds again, and releases are only built after the tests pass

## Version 2.0.1

- **New** — Added `--help` and `--version` flags for terminal usage
- **Fixed** — Filenames containing apostrophes (e.g., `It's fun time.7z`) no longer cause conversion failures

## Version 2.0.0

- **Standalone Application** — Converted from Nemo action to standalone Linux application with pip installation support
- **Expanded Format Support** — 80+ formats across 9 categories
- **GUI File Picker** — Launch without arguments to select files via native GTK file chooser
- **Per-Format Converters** — Dedicated converter classes for each format category
- **Complete Architecture Rewrite** — Modular design with clear separation of concerns
- **Advanced Batch Processing** — Sequential processing with real-time progress tracking, automatic output directory creation, mixed-format support, and detailed error collection
- **Automatic File Validation** — Multi-step conversion protection that detects temporary files, injects validation checks, and prevents cascading failures
- **Smart Format Preselection** — Usage-based learning system that tracks conversion history and pre-selects your most frequently used target formats
- **Intelligent Tool Optimization** — Automatic selection of best conversion tools
- **Advanced Error Handling** — Expandable error dialogs with command output, copy-to-clipboard, and GitHub issue reporting
- **Flexible Configuration System** — Custom conversion rules with quality presets, special cross-format rules, conversion exclusions, and output-restricted formats
- **Enhanced User Experience** — Desktop notifications with granular event control, keyboard navigation, cancellation support, and progress dialogs
- **Robust Dependency Management** — Cross-distribution package detection, automatic package manager identification, and installation command generation
- **Internationalization** — Full gettext support with translations for 18 languages
- **Debug Mode** — Color-coded logging to stdout via DEBUG trigger file
- **Desktop Integration** — Makefile, .deb packaging, and .desktop file support
- **Command Line Options** — Added --help and --version flags for terminal usage

## Version 1.1 (Nemo action)

- Added support for JPG files
- Fixed image rotation handling

## Version 1.0 (Nemo action)

- Initial release as Cinnamon Nemo action
- Basic single file conversion
- Support for common image, audio, and video formats
