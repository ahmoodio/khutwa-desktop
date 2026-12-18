# Start Khutwa

The desktop interface supports Linux, Windows and macOS. The public GitHub release includes a Linux x86_64 AppImage, Windows ZIP, and macOS ZIP/DMG packages.

- Linux source: `bash run.sh`; for an AppImage, make `Khutwa-Linux-x86_64.AppImage` executable and open it. If FUSE is missing, run `./Khutwa-Linux-x86_64.AppImage --appimage-extract-and-run`.
- Windows: install Python 3.12, then double-click `Start-Windows.bat`
- macOS: install Python 3.12, then open `Start-macOS.command`

First launch installs dependencies in this folder when needed. Extract the ZIP first.

Read [DESKTOP.md](DESKTOP.md) for data portability, PDF use, troubleshooting and native builds. Windows/macOS binaries have not been built or tested in this Linux workspace.

To create a Windows `.exe`, run **`Build-Windows.bat` on Windows**. The output is `release/Khutwa-Windows.zip`; keep the whole extracted folder together.

To create a macOS `.app` and `.dmg`, run **`Build-macOS.command` on macOS**. Copy the whole Khutwa folder out of the disk image before launching.

In the app, open **خطة المذاكرة** for separate daily sections, prayer times, day priorities and rebuilding tools. Review the draft and save to apply edits.

The old Linux interface remains available through `bash run-gtk.sh`.
