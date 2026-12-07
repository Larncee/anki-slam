#!/bin/sh
# Builds Anki Slam for macOS (dist/Anki Slam.app) or Linux (dist/Anki Slam).
# Requires Python 3 with tkinter (Linux: sudo apt install python3-tk).
set -e
cd "$(dirname "$0")"
python3 -m pip install --upgrade pyinstaller pillow
python3 -m PyInstaller --noconfirm --onefile --windowed --name "Anki Slam" --add-data "sounds:sounds" --add-data "assets:assets" --icon assets/logo.png anki_slam.py
echo
echo "Done! Your program is in the dist folder."
