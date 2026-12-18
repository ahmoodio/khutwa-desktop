# Khutwa reference review

References supplied by the owner: Instagram reels `Dg_klyMI7AY` and `DhB18uut7Kn`, reviewed from the two local MP4s. The first is 25 seconds, the second 46 seconds. Video frames, captions and on-screen lists were inspected across both complete timelines, with closer inspection of the demonstrated interaction regions. Audio tracks exist, but the available model cannot hear the returned audio. No audio transcription or claim of exhaustive per-frame visual inspection is made.

## Direction

- Product: Arabic textbook-first exam preparation for a student, with a real schedule and saved progress.
- Character: practical, legible, deliberate.
- World: study notes, a desk clock and a daily checklist.
- Moments: the working countdown and earned progress, rather than decorative surfaces.
- Signature: the current session links directly to the next study action.

## Video 1: all twenty observations

These are design criticisms in a general reference video, not demonstrations of software faults in Khutwa.

| Reference observation | Khutwa comparison and treatment |
| --- | --- |
| Arrows on every button | Keep directional and external-link icons only where meaningful; use Arabic-aware next/back directions |
| Dots between words | Remove decorative sidebar/browser dots; retain useful date and metadata punctuation |
| Overusing eyebrow labels | Keep the timer's functional session state; remove ornamental header treatment |
| Cream backgrounds | Neutral white light theme, preserving green brand accent |
| One italic headline word | No italic Arabic headings; no new italic emphasis introduced |
| Sparkle icons | None introduced; existing SVG icon set retained |
| Everything in a card | Flatten metrics, subject rows, library rows, priorities and prayer entries |
| The word “quiet” | No such product copy; `.quiet` remains an internal button style name |
| Numbered sections | Remove numbered decorative Gemini instruction boxes; difficulty ranks remain real data |
| Pulsing green dots | Remove nonfunctional sidebar/header dots; no looping pulses |
| Blurry hero glows | Remove radial washes, shadow glows and decorative timer circles |
| Instrument Serif | Not present; retain bundled Noto Sans Arabic |
| Colored left borders | Replace ornamental selection borders with neutral surface states; exam rows still have readable labels |
| Three icon cards in a row | Daily metrics become a flat strip with numbers and clear labels |
| Pills above headlines | No promotional pills; priority and saved-state text remain meaningful labels |
| The word “real” | No promotional claims introduced |
| Made-up stats | Continue using DesktopService/Progress records; no invented user or completion counts |
| Two-word sentences | Keep functional Arabic copy with enough context |
| Sections fading on scroll | No scroll-triggered entrances or hidden content |
| Dithering | No decorative texture or noise added |

## Video 2: demonstrated interactions

Timings below identify approximate demonstration windows, not a claim that the source reveals implementation timings.

| Window | Demonstration | Application treatment |
| --- | --- | --- |
| 0–4s | Dark-mode wipe | 420ms circular View Transition from the theme button; immediate fallback and reduced-motion support |
| 4–9s | Number odometer | Per-digit rolling only when backend completion, remaining-minute or streak counts change |
| 9–13s | Text decode | Not applied to readable Arabic or instructions; scrambling study text would reduce legibility |
| 13–18s | Drag lift | Daily priority choices lift and reorder using mouse/touch pointer gestures; arrow buttons and Alt+Up/Down provide alternatives; selected order persists in the draft |
| 18–22s | Avatar fan-out | Adapt to actual subject shortcuts; no fictional people or collaboration features |
| 22–26s | Toast stack | Bounded stack of up to three real notifications with independent dismissal |
| 26–30s | Swipe actions | Horizontal touch swipe reveals real review/details buttons; explicit options button and keyboard access remain |
| 30–34s | Checkmark draw | Drawn completion check around the existing semantic checkbox; credit remains backend-controlled |
| 34–39s | Carousel depth | All upcoming exams accessible in a scroll/snap panel with active depth and previous/next controls |
| 39–43s | Delete collapse | Short row collapse after backend acceptance; discard/restore behavior remains available |

Motion uses one easing curve, transform/opacity wherever possible, and no third-party runtime. Transitions are approximate adaptations of independent examples, not a pixel-for-pixel clone of a complete application.

## Related technical fixes

- Notifications no longer overwrite the previous message immediately.
- All eight upcoming exams are accessible instead of silently truncating the list to three.
- Scroll position, focused controls, and expanded days survive a live redraw.
- Rapid navigation ignores stale asynchronous destination renders.
- Action buttons reject duplicate clicks until their request finishes.
- Gemini retains form checkbox choices after failed requests.
- Long modal bodies scroll independently while keeping actions reachable; narrow layouts use a bottom sheet.
- Daily settings updates preserve fields not included in a partial change.
- Manual priority ordering is validated before use, affects weighting, and breaks ties within a shared exam date; nearest-exam urgency remains first.
- Existing Linux software-rendering startup fallback is preserved.

## Verification

Local: 227 Python tests passed after restoring historical test fixtures to the temporary test checkout. These include three new priority ordering/partial-update/validation regressions. Seven views and editor dialogs rendered through the Node contract harness with real backend JSON. JS syntax and Python compilation passed.

CI browser check: `tests/check_web_ui.py` uses the real DesktopService in a temporary profile; only the Qt transport is substituted. It checks seven views at 1320, 768 and 390 pixels, overflow, real completion, theme persistence, daily priorities, draft discard, deletion/restore, simulated Gemini transport failure, reduced motion, and page errors. It saves screenshots. No production API key or user profile is used. The GitHub workflow gates AppImage publication on these checks and the existing packaged native UI checks.

Limitations: this session blocks local Chromium and native display access, so browser/native checks execute in GitHub CI. No live Gemini request or live Ministry PDF download is performed by the automated UI test. Windows and macOS artifacts are built and launch-checked on their own runners; publication follows only after the complete desktop build succeeds. Generic avatars and text scrambling are deliberately not added as study features.

Design guidance adapted from **unslop by Damir Sokolovsky (@heydamir)**, CC BY 4.0: https://heydamir.design/unslop

## Modified files and components

| Files | Components changed |
| --- | --- |
| `ui/app.css`, `ui/index.html` | Neutral surfaces, Arabic layout, responsive planner, modal sheets, loading state, focus and checkbox styles |
| `ui/app.js`, `ui/motion.js` | Theme wipe, rolling counts, notifications, priority drag, touch actions, subject shortcuts, exam carousel, animated deletion, navigation and form recovery |
| `ui/browser-header.html` | Match simplified app surfaces and readable Arabic captions |
| `daily_planner.py` | Validate and persist manual priority ordering; preserve partial day settings |
| `desktop_app.py` | Verify the new motion asset is bundled; retain Linux rendering fix |
| `tests/test_daily_planner.py`, `tests/check_desktop_ui.cjs`, `tests/check_web_ui.py` | Planner regressions, template contract, real-backend browser checks and screenshots |
| `.github/workflows/build-desktop.yml`, `.github/workflows/publish-release.yml` | Gate publication on browser and native checks; update platform downloads from verified builds |
| `design/REFERENCE-REVIEW.md` | Reference mapping, design decisions, test evidence and limitations |

Browser checks passed in GitHub run 50255387316 after correcting narrow planner overflow, interrupted theme transitions and pointer dragging. All seven views passed at each tested width without page errors.

## Final release verification

- [Desktop build 50255387316](https://github.com/ahmoodio/khutwa-desktop/actions/runs/50255387316): success on Linux, Windows x64, macOS Apple Silicon and macOS Intel. Every packaged native UI probe reached the focus screen and all 14 daily sections.
- Linux AppImage probe: success after extraction/mounting, with the new bundled motion asset.
- [Native publisher 50256881579](https://github.com/ahmoodio/khutwa-desktop/actions/runs/50256881579): success.
- All seven assets on [release v1.0.1](https://github.com/ahmoodio/khutwa-desktop/releases/tag/v1.0.1) were replaced with the verified redesign builds on 2026-12-18.
- Browser screenshots are retained in the desktop build's `Khutwa-UI-checks` artifact. Desktop and narrow screenshots were visually inspected.
- Existing schedules, completion records, PDFs and API key storage were not migrated or overwritten by this work.
