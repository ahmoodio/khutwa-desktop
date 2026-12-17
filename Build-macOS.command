#!/bin/bash
set -e
cd -- "$(dirname -- "$0")"
trap 'echo "Build failed. Read the error above."; read -r -p "Press Return to close..."' ERR
if ! command -v python3 >/dev/null; then
  echo 'Install Python 3.12 from python.org, then run this builder again.'
  read -r -p 'Press Return to close...'
  exit 1
fi
if [ "$(uname -s)" != 'Darwin' ]; then
  echo 'This builder must run on macOS.'
  exit 1
fi
if ! command -v create-dmg >/dev/null; then
  if command -v brew >/dev/null; then
    echo 'Installing create-dmg through Homebrew...'
    brew install create-dmg
  else
    echo 'For a styled DMG, install create-dmg: https://github.com/create-dmg/create-dmg'
    echo 'Homebrew is unavailable; this build will use the built-in hdiutil fallback.'
  fi
fi
if [ ! -x .build-venv/bin/python ]; then python3 -m venv .build-venv; fi
.build-venv/bin/python -m pip install -r requirements-build.txt
.build-venv/bin/python -m unittest discover -s tests -p test_desktop_service.py
.build-venv/bin/python -m unittest discover -s tests -p test_daily_planner.py
.build-venv/bin/python build_native.py
echo 'Built release/Khutwa-macOS.zip and release/Khutwa-macOS.dmg'
echo 'The ZIP and disk image contain Khutwa.app and a fresh data folder.'
open release
read -r -p 'Press Return to close...'
