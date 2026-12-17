#!/usr/bin/env bash
set -e
khutwa_app_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$khutwa_app_dir/launch.py" "$@"
