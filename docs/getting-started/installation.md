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
# Download the latest release
wget -O /tmp/simplyconvertfile.deb \
  "$(curl -s https://api.github.com/repos/ThigSchuch/SimplyConvertFile/releases/latest \
  | grep -o '"browser_download_url": "[^"]*\.deb"' \
  | cut -d'"' -f4)"

# Install it
sudo dpkg -i /tmp/simplyconvertfile.deb
sudo apt-get install -f
```

Or download manually from the [Releases page](https://github.com/ThigSchuch/SimplyConvertFile/releases) and install:

```bash
sudo dpkg -i simplyconvertfile_*.deb
sudo apt-get install -f  # install dependencies if needed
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

## Via pip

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

## System-wide Install

```bash
sudo make install
```

## Build .deb Package

```bash
make deb
```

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


## Nemo File Manager Integration

If you use the Cinnamon desktop, you can integrate SimplyConvertFile into Nemo's context menu.


**Cinnamon Spices (recommended)**

1. Search in the Menu for "Actions" and open it.
2. Go to the "Download" tab and search for "Simply".
3. Click to install "SimplyConvertFile" to your actions.
4. Back to the "Installed" tab, find "SimplyConvertFile" and click "Enable".

You can get more information on [Cinnamon Spices here](https://cinnamon-spices.linuxmint.com/actions/view/69).


**If installed from source / pip** (the `packaging/` directory is available):

```bash
cp packaging/simplyconvertfile.nemo_action ~/.local/share/nemo/actions/
```

**If installed via APT or .deb**:

```bash
mkdir -p ~/.local/share/nemo/actions
curl -fsSL https://raw.githubusercontent.com/ThigSchuch/SimplyConvertFile/main/packaging/simplyconvertfile.nemo_action -o ~/.local/share/nemo/actions/simplyconvertfile.nemo_action
```

**To Uninstall the Nemo Action**:

```bash
rm -rf ~/.local/share/nemo/actions/simplyconvertfile*
```

## Verification

After installation, run `simplyconvertfile` from the terminal or find it in your application menu.
