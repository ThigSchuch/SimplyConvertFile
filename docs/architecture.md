---
layout: default
title: Architecture
parent: Contributing
nav_order: 3
---

# Architecture
{: .no_toc }

The project follows clean code principles with a well-organized, modular architecture.

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Project Structure

```
src/simplyconvertfile/
├── __init__.py
├── __main__.py          # Module entry point (python -m simplyconvertfile)
├── actions/             # Workflow orchestration
│   ├── base.py          # Abstract base class for actions
│   ├── batch.py         # Batch conversion workflow
│   ├── batch_helpers/   # Batch processing utilities
│   │   ├── error_handler.py     # Error collection and reporting
│   │   ├── file_processor.py    # Individual file conversion logic
│   │   ├── format_validator.py  # Format validation and compatibility
│   │   ├── output_manager.py    # Output directory management
│   │   └── state_manager.py     # Batch state tracking and UI
│   └── single.py        # Single file conversion workflow
├── bootstrap.py         # Builds the application context
├── cli.py               # Conversion without windows (--to)
├── config/              # Configuration and format definitions
│   ├── formats.py       # Format groups and conversion rules
│   ├── schema.py        # Settings validation
│   ├── settings.json    # Default system settings (read-only)
│   ├── settings.py      # Settings file parser and manager
│   ├── types.py         # Type definitions and enums
│   └── user_settings.json # User customizations template
├── converters/          # Command-template conversion logic
│   ├── base.py          # Converter class, builds commands from settings.json templates
│   └── helpers/         # Conversion execution utilities
│       ├── commands.py           # Command template processing
│       ├── constants.py          # Converter constants and defaults
│       ├── conversion_manager.py # Conversion coordination
│       ├── error_manager.py      # Error handling and reporting
│       ├── errors.py             # Error type definitions
│       ├── execution.py          # Command execution engine
│       ├── file_manager.py       # File operations and temp files
│       ├── progress_tracker.py   # Progress monitoring
│       ├── sanitizer.py          # Dangerous command detection
│       ├── temp_file.py          # Temporary file management
│       ├── template_processor.py # Template processing utilities
│       └── validation.py         # Tool availability validation
├── context.py           # AppContext: the services shared by the application
├── core/                # Core business logic
│   └── factory.py       # Factory pattern for converter instantiation
├── main.py              # Application entry point
├── po/                  # Translation files (18 languages)
├── resources/           # Application resources (icons)
├── ui/                  # User interface components
│   ├── aui.py           # Advanced UI components
│   ├── dialogs.py       # GTK dialog windows
│   ├── gi.py            # GTK initialization
│   ├── icons.py         # Icon theme management
│   ├── keyboard.py      # Focus outline, close shortcuts and type-ahead
│   ├── launcher.py      # Drag and drop start window
│   ├── notifications.py # Desktop notification service
│   └── settings_editor.py # Settings form
└── utils/               # Utility functions
    ├── dependencies.py  # Dependency detection and installation
    ├── logging.py       # Logging configuration
    ├── text.py          # Internationalization and text constants
    ├── usage_tracker.py # Usage tracking and smart preselection
    └── validation.py    # File validation utilities
```

## Design Patterns

### Factory Pattern

The `ConverterFactory` creates the `Converter` for a source file and a target format, using the format groups and conversion rules:

```python
converter = ConverterFactory.create_converter(context, Path("image.jpg"), "PNG")
```

The `context` is the `AppContext` that `create_context()` builds once in `main()`. It holds the logger, text, settings, format configuration, validator, notification service, dependency manager and usage tracker, and is passed to everything that needs them.

### Strategy Pattern

There is a single `Converter` class. The conversion strategy is data: each conversion runs the command template that `settings.json` defines for it (ImageMagick, FFmpeg, LibreOffice, etc.).

### Template Method Pattern

`BaseAction` defines the workflow skeleton, while `Action` and `BatchAction` implement specific steps.

## Key Components

### Actions Layer (`actions/`)

Orchestrates the conversion workflow: file validation, format detection, user interaction (dialogs), error handling, notifications, and progress tracking.

### Converters Layer (`converters/`)

Implements the conversion logic in a single `Converter` class driven by command templates. Features template-based command building with placeholder substitution, subprocess management with cancellation support, progress monitoring, multi-step command execution, and tool-agnostic design.

**Converter Helpers** provide:

| Component | Purpose |
|:----------|:--------|
| `CommandExecutor` | Manages subprocess execution with cancellation |
| `CommandParser` | Splits commands and detects shell operators and the tools they use |
| `CommandSanitizer` | Detects dangerous commands before execution |
| `ConversionManager` | Orchestrates the conversion workflow |
| `ErrorManager` | Collects and formats error information |
| `FileManager` | Handles file operations and temporary files |
| `ProgressTracker` | Monitors and reports conversion progress |
| `TempFileManager` | Creates and cleans up temporary files and directories |
| `TemplateProcessor` | Processes command templates with dynamic substitution and checks intermediate files in multi-step conversions |
| `ToolValidator` | Checks that the command-line tools a command needs are installed |

### Configuration Layer (`config/`)

Maps formats to groups and converters, reads and validates settings, manages type definitions and enums.

### Core Layer (`core/`)

Business logic: `ConverterFactory` determines and instantiates the right converter.

### UI Layer (`ui/`)

GTK-based user interface: the start window, the settings form, selection dialogs, progress bars with cancellation, error and information dialogs, icon theme integration, and desktop notifications.

### Utils Layer (`utils/`)

Cross-cutting concerns: text and internationalization, usage tracking for smart format preselection, dependency management with cross-distribution package detection, file validation, and color-coded debug logging.
