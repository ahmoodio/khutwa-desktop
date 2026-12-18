#!/usr/bin/env bash
set -e
khutwa_app_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x /usr/bin/python3 ]]; then
    echo 'Python is required. Install it with: sudo pacman -Syu --needed python' >&2
    exit 1
fi
/usr/bin/python3 "$khutwa_app_dir/check_dependencies.py"
exec /usr/bin/python3 "$khutwa_app_dir/gtk_app.py" "$@"
