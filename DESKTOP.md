# Khutwa desktop — Linux, Windows and macOS

The default app now uses Qt WebEngine with an Arabic interface, light/dark themes, a focus timer, daily checklists, a full timetable editor, subject priorities, Gemini drafts, progress and a PDF library. The previous Linux GTK interface remains available through `run-gtk.sh`.

## Run the source folder

Extract the whole ZIP into a writable folder first. Keep the files together.

- **Windows:** Install Python 3.12 from python.org (enable **Add Python to PATH**). Double-click `Start-Windows.bat`.
- **macOS:** Install Python 3.12 from python.org. Open `Start-macOS.command`, or run `python3 launch.py` in Terminal. If extraction lost executable permissions, run `chmod +x Start-macOS.command`.
- **Linux / CachyOS:** Run `bash run.sh` with Python 3.10+ installed and a graphical desktop. An existing working PyQt6 + QtWebEngine installation is supported. Otherwise the launcher installs PySide6 in the folder's `.venv`.

First launch needs internet to download dependencies. On subsequent launches, the timetable, timer and local PDFs work offline. Gemini and Ministry pages need internet. Linux also needs the system libraries required by Qt/X11 or Wayland; these are usually present on a desktop installation. The launcher reports installation failures in its terminal.

Supported OS and CPU versions depend on the installed Qt release. Use a currently supported Windows, macOS or Linux desktop and a compatible Python architecture. Do not copy a `.venv` from Linux to Windows/macOS: the launcher creates a platform-specific environment. The clean sharing ZIP excludes `.venv`.

## Data and PDFs

Everything belonging to your study profile lives in `data/` beside the source or native executable. For a macOS native build it lives beside `Khutwa.app`. Extract outside read-only disk images and do not run from inside a ZIP. Keep the whole folder when moving or backing it up. Close the app before moving it, and close the old GTK version before running the new interface against the same data.

The distribution marker starts a fresh profile and prevents importing a friend's old `.local` profile. The sharing ZIP can include the Ministry PDFs already in the library; completion history, customized plans, browser cookies, caches and API keys are excluded. Zipping your working folder manually includes whatever personal study data you leave in `data/`.

## Daily sections, priorities and prayer times

**خطة المذاكرة** now has a section for every date, with its own timeline, study minutes, exam times, prayer strip and ranked upcoming subjects. Date buttons jump directly to a section. Choose **وقت وأولويات اليوم** to set that day's available hours, study budget, rest flag, note, extra subject priorities and five prayer times. Global defaults are under **أوقات الدراسة والصلاة**.

Choose **إعادة توزيع هذا اليوم** or **إعادة توزيع الأيام** to create a revised draft, review it, then **حفظ وتطبيق**. Rebuilding preserves exams, elapsed events, completed tasks and the source task of an active manual timer. Future work is allocated by exam proximity, subject priority, difficulty and weak-topic status. All active high-priority subjects get early support; writing-only subjects stay short. Exam mornings get familiar recall, a travel buffer and recovery before the next subject. Weekends during the exam window have lighter budgets. Existing textbook references are carried forward; coverage is not automatically guaranteed by time allocation.

Prayer times use an offline solar estimate for Seeb or Muscat, with 18° Fajr/Isha angles and a shadow factor of 1 for Asr. They are **not an official Ministry or mosque timetable**. The app labels estimates and lets you enter the local times for every day. Calculated intervals reserve the chosen prayer-break duration. A conflict with preserved work is shown for review; the app does not move fixed exams or completed work. Solar equations: [NOAA](https://gml.noaa.gov/grad/solcalc/solareqns.PDF).

Gemini receives the same per-day availability, budgets, priorities and protected prayer/travel/recovery windows. Generated study is validated against those constraints before being offered as a draft.

The sharing/native package includes a freshly generated timetable derived only from the shipped template. It never copies your personal customized timetable or progress.

## Using the interface

- **التركيز:** live timer, next exam, daily tasks and weak-topic notes. A finished timer does not automatically mark work complete.
- **خطة المذاكرة / المواد:** add, edit or archive subjects and sessions, adjust exam dates, then choose **حفظ وتطبيق**. Draft edits do not change the running timetable until saved.
- **توليد جدول:** add subjects and exam dates first; enter your Gemini API key and instructions, generate, review the draft, and save it. The model name is editable. Keys remain in memory unless you choose the optional OS credential vault. Windows Credential Manager and macOS Keychain are supported; an unavailable vault never falls back to plaintext storage.
- **الملفات وزاويتي:** open the Ministry page in the native embedded browser, view PDFs in Qt's built-in viewer, or import a PDF from disk. Downloaded PDFs can be assigned to a subject. This is a PDF reader; it does not add annotation editing.
- **إنجازي:** real recorded progress and milestones.

Shortcuts: Ctrl+1 focus, Ctrl+2 / Ctrl+E timetable, Ctrl+L library, Ctrl+M floating timer. Use Tab and Enter/Space for keyboard controls. Standard Quit follows the platform. Closing may leave the app in the tray when background mode is enabled; use Quit to stop it.

The remote browser has no access to the local app bridge. Gemini receives subjects, exams and your generation instructions, without PDFs, progress records or session notes. API usage is charged/limited according to your own Google account.

## Build a native package

On a Windows PC with Python installed, double-click **`Build-Windows.bat`**. It creates a local build environment, installs dependencies, runs the desktop backend tests and produces **`release/Khutwa-Windows/Khutwa.exe`** plus **`release/Khutwa-Windows.zip`**. Send the ZIP and keep its whole extracted folder together; recipients do not need Python. This is a portable folder build, so the `.exe` needs its bundled `_internal` folder.

**Windows and macOS binaries have not been built or tested in this Linux workspace.** The source launchers and native build configuration are included. Build on each target OS; PyInstaller does not cross-compile desktop apps.

```sh
python -m venv .build-venv
# Windows: .build-venv\Scripts\activate
# macOS/Linux: source .build-venv/bin/activate
python -m pip install -r requirements-build.txt
python -m unittest discover -s tests -p test_desktop_service.py
python build_native.py
```

On macOS, double-click **`Build-macOS.command`** to build **`Khutwa.app`**, **`release/Khutwa-macOS.zip`** and **`release/Khutwa-macOS.dmg`** using [create-dmg](https://github.com/create-dmg/create-dmg). The macOS builder installs it through an existing Homebrew installation when missing. You can also install it yourself with `brew install create-dmg`. If neither create-dmg nor Homebrew is available, packaging uses the built-in `hdiutil` fallback with a basic layout. The CI build installs create-dmg and skips its cosmetic Finder AppleScript in the noninteractive session. Copy the whole Khutwa folder out of the mounted disk image into Documents before launching; the portable data folder must be writable.

On Linux, the native build creates `release/Khutwa-Linux.zip`. If `appimagetool` is installed or `APPIMAGETOOL` points to it, it also creates `release/Khutwa-Linux-x86_64.AppImage`. The AppImage stores writable study data beside itself in a `Khutwa/data` folder. If FUSE is unavailable, launch with `--appimage-extract-and-run`.

Native packages include Python and Qt, so recipients do not install Python. Build macOS Intel and Apple Silicon packages on matching hosts. GitHub Actions builds Linux x86_64, Windows x64, Apple Silicon macOS, and Intel macOS artifacts on pushes to `main` and version tags. The public Releases page receives all four platform builds.

macOS builds are not signed with a Developer ID or notarized unless you configure your own signing/notarization. Windows builds are unsigned unless you sign them. Distribution signing is not configured here. Native builds start with a fresh progress profile and an exam-aware template timetable; copy your chosen PDF library into their `data/exam-resources` folder separately if desired.

Packaging references: [Qt deployment](https://doc.qt.io/qtforpython-6/deployment/index.html), [PyInstaller operating modes](https://pyinstaller.org/en/stable/operating-mode.html). Qt/PySide and bundled dependencies retain their licenses; review distribution requirements when publishing a binary. Included font licenses are in `ui/fonts/LICENSE.txt`.


## Khutwa 1.1: subjects and units

Open Materials / المواد to add a subject by hand or import a syllabus with Gemini. Units have titles, lesson lists and optional textbook references. Review AI proposals, add the selected entries to the draft, then choose Save and apply. Biology starts in the archive and can be restored explicitly. Add an exam date to include a new subject in exam-based scheduling.

Windows users can choose Khutwa-Windows-x64-Setup.exe or the portable ZIP. Setup upgrades preserve the existing data folder; uninstall removes the app and leaves study data. macOS ZIPs include Khutwa.app. The current version appears in Settings; Linux can also run the AppImage with --version.
