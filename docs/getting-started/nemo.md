---
layout: default
title: Nemo Integration
parent: Getting Started
nav_order: 3
---

# Nemo Integration

If you use the Cinnamon desktop, you can convert files from Nemo's context menu. [Install SimplyConvertFile]({% link getting-started/installation.md %}) first, then add the action in one of these ways.

## Cinnamon Spices (recommended)

1. Search in the Menu for "Actions" and open it.
2. Go to the "Download" tab and search for "Simply".
3. Click to install "SimplyConvertFile" to your actions.
4. Back to the "Installed" tab, find "SimplyConvertFile" and click "Enable".

You can get more information on [Cinnamon Spices here](https://cinnamon-spices.linuxmint.com/actions/view/69).

## From the Source Folder

If you cloned the repository:

```bash
mkdir -p ~/.local/share/nemo/actions
cp packaging/simplyconvertfile.nemo_action ~/.local/share/nemo/actions/
```

## With a Download

If you installed a package:

```bash
mkdir -p ~/.local/share/nemo/actions
curl -fsSL https://raw.githubusercontent.com/ThigSchuch/SimplyConvertFile/main/packaging/simplyconvertfile.nemo_action -o ~/.local/share/nemo/actions/simplyconvertfile.nemo_action
```

## Removing the Action

```bash
rm ~/.local/share/nemo/actions/simplyconvertfile.nemo_action
```
