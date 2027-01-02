---
layout: default
title: Installation
parent: Getting Started
nav_order: 1
---

# Installation
{: .no_toc }

## Table of Contents
{: .no_toc .text-delta }

1. TOC
{:toc}

---

## Via APT Repository (recommended)

Add the SimplyConvertFile APT repository to get automatic updates via `apt upgrade`:

```bash
# Import the signing key
curl -fsSL https://thigschuch.github.io/SimplyConvertFile/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/simplyconvertfile.gpg

# Add the repository
echo "deb [signed-by=/usr/share/keyrings/simplyconvertfile.gpg] https://thigschuch.github.io/SimplyConvertFile/ stable main" | sudo tee /etc/apt/sources.list.d/simplyconvertfile.list

# Install
sudo apt update && sudo apt install simplyconvertfile
```

To update later:

```bash
sudo apt update && sudo apt upgrade
```

## Via .deb Package

Download and install the latest `.deb` release directly from the terminal:

```bash
curl -fsSL https://api.github.com/repos/ThigSchuch/SimplyConvertFile/releases/latest | grep -o 'https://[^"]*\.deb' | xargs wget -O /tmp/simplyconvertfile.deb
sudo apt install /tmp/simplyconvertfile.deb
```

Or download manually from the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases) and install:

```bash
sudo apt install ./simplyconvertfile_*.deb
```

## Via .rpm Package

Download the latest `.rpm` from the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases) and install it (Fedora, RHEL and derivatives):

```bash
sudo dnf install ./simplyconvertfile-*.rpm
```

## Via AppImage

Download the latest `.AppImage` from the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases), make it executable and run it:

```bash
chmod +x simplyconvertfile_*_x86_64.AppImage
./simplyconvertfile_*_x86_64.AppImage
```

The AppImage contains the application only. It uses the Python 3, GTK 3 and PyGObject installed on your system, plus the conversion tools listed in [Dependencies]({% link getting-started/dependencies.md %}).

### Updating the AppImage

AppImages from version 2.2.0 onwards can be updated with [AppImageUpdate](https://github.com/AppImageCommunity/AppImageUpdate/releases), which downloads only the parts that changed:

```bash
chmod +x appimageupdatetool-x86_64.AppImage
./appimageupdatetool-x86_64.AppImage simplyconvertfile_2.2.0_x86_64.AppImage
```

Use the name of the file you have. The new version is saved as a separate file in the current folder, and the old one is kept.

## From Source

Clone the repository and install it with pip:

```bash
git clone https://github.com/ThigSchuch/SimplyConvertFile.git
cd SimplyConvertFile
pip install .
```

Then optionally add desktop integration:

```bash
cp packaging/simplyconvertfile.desktop ~/.local/share/applications/
cp src/simplyconvertfile/resources/icon.png ~/.local/share/icons/hicolor/48x48/apps/simplyconvertfile.png
gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor/
update-desktop-database ~/.local/share/applications/
```

### System-wide

Or install it for every user, from the same folder:

```bash
sudo make install
```

## Development Builds

Every change to the `development` branch that passes the tests is published as a pre-release, such as `v2.2.0-dev1`, on the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases). Use one to try a feature or a fix before it is released, and install it like any other package above.

{: .warning }
> Development builds may be unstable. Use the latest release for everyday work.

A `.deb` development build is replaced by the final version when that is released, if you use the APT repository. With [AppImageUpdate](#updating-the-appimage), a development AppImage updates to the newest build, whether that is a development build or a release.

## Verification

After installation, run `simplyconvertfile` from the terminal or find it in your application menu.

## Nemo File Manager Integration

To convert files from Nemo's context menu, see [Nemo Integration]({% link getting-started/nemo.md %}).

## Uninstall

```bash
sudo apt remove simplyconvertfile
# or
sudo dnf remove simplyconvertfile
# or
sudo make uninstall
# or
pip uninstall simplyconvertfile
# Also delete config files
rm -rf ~/.config/simplyconvertfile
```
