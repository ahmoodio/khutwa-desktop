#!/usr/bin/python3
"""Check the portable app's desktop libraries without starting a GUI."""
import sys


def main():
    missing=[]
    try:import gi
    except ImportError:missing.append('python-gobject')
    else:
        for namespace,version,package in (('Gtk','4.0','gtk4'),('Adw','1','libadwaita'),('WebKit','6.0','webkitgtk-6.0')):
            try:
                gi.require_version(namespace,version)
                getattr(__import__('gi.repository',fromlist=[namespace]),namespace)
            except (ValueError,ImportError):missing.append(package)
    try:import cairo
    except ImportError:missing.append('python-cairo')
    if missing:
        print('Khutwa needs these CachyOS packages: '+', '.join(missing),file=sys.stderr)
        print('Install/update the required packages, then run the app again:',file=sys.stderr)
        print('sudo pacman -Syu --needed python python-gobject python-cairo gtk4 libadwaita webkitgtk-6.0 gtk3 xorg-xwayland libx11',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
