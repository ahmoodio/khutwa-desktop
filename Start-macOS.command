#!/bin/bash
cd -- "$(dirname -- "$0")" || exit 1
if ! command -v python3 >/dev/null; then
  echo 'Install Python 3.12 from python.org, then open this launcher again.'
  read -r -p 'Press Return to close...'
  exit 1
fi
python3 launch.py "$@"
khutwa_status=$?
if [ "$khutwa_status" -ne 0 ]; then read -r -p 'Could not start. Press Return to close...'; fi
exit "$khutwa_status"
