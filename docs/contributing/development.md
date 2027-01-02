---
layout: default
title: Development
parent: Contributing
nav_order: 1
---

# Development Guide

## Areas for Improvement

- **New format support** — Add more conversion rules
- **Performance** — Optimize conversion commands
- **UI improvements** — Better progress indication, layout enhancements
- **Known bugs** — Each entry in `tests/known_bugs.txt` is a test that fails because of a real bug; fixing the bug means deleting its entry
- **Translations** — Improve existing translations, add more languages

## Development Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/ThigSchuch/SimplyConvertFile.git
   cd SimplyConvertFile
   ```

2. Create a virtual environment and install the development dependencies:
   ```bash
   python3 -m venv venv
   venv/bin/pip install -e ".[dev]"
   ```

3. Make your changes

4. Run the tests:
   ```bash
   make test
   ```
   Use `make coverage` for a coverage report (CI requires at least 97%) and `ARGS` to pass options to pytest, for example `make test ARGS="-k validation"`. The tests use a fake GTK, so no system GTK libraries are needed. Tests marked `real_tools` run the shipped templates with the command-line tools installed on your machine and skip the conversions it cannot run.

5. Test with various file types

6. Submit a pull request

## Building a .deb Package

```bash
make deb
```

The package is created in `dist/`.
