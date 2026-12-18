Khutwa 1.1.1 fixes PDF deletion and portable data cleanup.

- Deleting a PDF from the library now asks for confirmation, removes the entry and deletes the actual PDF file from disk once no other entry uses it.
- The Linux AppImage stores its portable `Khutwa/data` folder beside the AppImage, including downloaded, imported and exported PDFs.
- Existing schedules, progress and remaining PDFs are preserved when updating.

Khutwa 1.1.0 adds subjects and structured units to the study planner.

- Biology is available in archived subjects and can be restored explicitly.
- Add subjects, units, topics and textbook references manually.
- Import a syllabus or request an outline with Gemini, review it, then add selected courses to the draft.
- Existing course priorities, lessons, saved progress and PDFs are preserved.
- Unit titles and supplied textbook references feed automatic and AI timetables.
- Simpler subject directory, searchable lessons, clearer archive controls and cached planning calculations.
- Version number is visible in Settings and through `--version`.

Downloads:

- Linux: `Khutwa-Linux-x86_64.AppImage` (make it executable), or the portable ZIP. FUSE-free launch: `--appimage-extract-and-run`.
- Windows: `Khutwa-Windows-x64-Setup.exe` installs for the current user. Upgrades and uninstall preserve the data folder. The portable ZIP remains available.
- macOS: choose Apple Silicon or Intel. The ZIP contains `Khutwa.app`; copy the whole Khutwa folder from the DMG to a writable location before launching.

Use **Save and apply / حفظ وتطبيق** to commit a reviewed draft. Adding a course does not invent an exam date; add its exam to include it in exam-based scheduling. AI-generated outlines must be checked against your actual textbook.
