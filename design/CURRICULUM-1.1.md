# Khutwa 1.1: subjects and units

## Product and design direction

Khutwa helps a student turn their textbook and exam dates into a daily study plan. The subject workspace should read like a curriculum index: practical, legible and deliberate. Existing Arabic Noto typography, green accent and neutral surfaces remain. Unit titles and real exam dates provide the content; plain expandable lists replace repeated cards. The useful signature is the link from a subject's units to its next exam and study sessions.

Audit of the previous subject view: syllabus content lived in one undifferentiated text field; active courses repeated metadata badges and action rows; archived subjects had no unit editor; adding a course did not point clearly to the missing exam date. Planning calculations were repeated on each editor read, and full unit content would unnecessarily enlarge timer snapshots.

Changes follow the unslop spacing, type, Arabic layout, copy and interaction guidance. Inputs and action rows use the existing scale, subjects are separated by hairlines, units expand in place, the archive is visually distinct, and every interaction has a keyboard/tap alternative. No marketing illustrations, fake statistics, decorative gradients or new animation library were added.

## Subject and unit behavior

- Biology (`الأحياء`) is supplied as an archived option in fresh plans and older editable plans that do not already have a Biology entry. Merely reading a plan does not write to disk or schedule Biology.
- Each subject can contain up to 60 units. A unit has a stable ID, title, individual topics and an optional textbook reference. Manual edits can add, change or remove units.
- Saving an archived subject's units keeps it archived. Restoration is explicit and does not fabricate an exam date or restore old study events.
- A subject without an exam displays an Add exam action. Existing exam dates can be opened directly from the subject row.
- Searching matches subjects, unit titles and individual lessons.
- Both the deterministic scheduler and the timetable Gemini prompt receive the structured curriculum. Sessions use supplied unit/topic names and textbook references. A short pre-exam recall buffer stays a familiar review rather than introducing new content.

## Gemini curriculum import

The student pastes a syllabus/table of contents or asks for an outline. Gemini returns a schema-constrained proposal. It can add new subjects and units to existing subjects, without changing exam dates or claiming completion. Existing subject names are reused to match records. Existing priorities, difficulty, study mode and lessons are retained; AI additions do not silently delete existing topics. Suggestions must be reviewed against the actual textbook, and page numbers are not invented.

The preview lets the student select subjects and choose whether to activate them. Matching archived Biology stays archived by default. The proposal is added to the draft only after review, and the live plan changes only through Save and apply. Failed, cancelled or stale AI proposals cannot overwrite newer manual edits. Only the pasted instructions and existing subject names/archive flags are sent for curriculum import; PDF files, activity and review notes are excluded. Keys use the existing memory/keyring handling.

## Optimization and data preservation

- Daily editor calculations are cached and invalidated when the draft changes.
- Immutable exam/prayer information for a selected live day is cached until the saved plan reloads.
- Timer snapshots carry a unit count rather than retransmitting every topic each second.
- Unit IDs remain stable when editing the same units. Bulk import is validated before it mutates the draft.
- Existing saved progress, archived events and PDFs remain governed by the existing persistence model.

## Distribution

The visible application version and `--version` identify 1.1.0. Linux keeps its AppImage and portable ZIP. Windows adds a real per-user NSIS setup EXE alongside the portable ZIP. Setup excludes an existing data folder from overwrite, and uninstall keeps saved schedules/PDFs. The Windows runner tests install, native UI launch, reinstall and uninstall with data-preservation assertions. macOS keeps separate Apple Silicon/Intel app ZIPs and DMGs, now with bundled brand icons and version metadata.

A release is published only after all four platform jobs succeed. Release assets are assembled from the exact tested workflow run and the tag derives from the built `app_version.py`, not from an unrelated current branch head.

## Verification and limits

The Python suite covers manual/AI units, archived Biology, stable IDs, malformed input, additive merging, stale/cancelled requests, cache invalidation and unit-based scheduling. Browser checks use the real DesktopService through a test transport and cover Biology editing/restoration, manual units, reviewed Gemini import, saved metadata, unit search and narrow modal controls. Network responses in these tests are controlled; no production API key is used and no live Gemini response is claimed.

New feature checks supplement the previous seven-view/three-width tests and native launch checks. Platform-specific execution and publication outcomes are recorded after the release build completes.

Design guidance adapted from **unslop by Damir Sokolovsky (@heydamir)**, CC BY 4.0: https://heydamir.design/unslop
