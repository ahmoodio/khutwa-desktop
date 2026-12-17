# Khutwa

Arabic desktop study planner with per-day sections, exam-aware priorities, editable prayer estimates, textbook practice, progress, local PDFs and Gemini timetable drafts.

## Native packages

Pushing main starts GitHub Actions builds for Windows x64, macOS Apple Silicon and macOS Intel. Open Actions → Build desktop → the latest successful run, then download the matching artifact. Windows ZIP contains Khutwa.exe with its dependencies; macOS artifacts include Khutwa.app in a ZIP and a DMG. Extract/copy the whole Khutwa folder into a writable location before running.

Builds are not Developer ID signed or notarized. See DESKTOP.md for launchers, platform dependencies and local build commands. Generated binaries have not been validated until the workflow succeeds.

Only source and the built-in example timetable are committed. Personal progress, custom timetable files, browser sessions and API keys are excluded. Each native build creates a fresh exam-aware timetable and data folder.
