# Desktop interface redesign

Direction: a calm, practical daily study workspace inspired by textbooks, paper and a desk clock. The main moment is a live timer beside a concise checklist. A small next-step marker connects the current session to what comes next. Keep the real Khutwa identity and green accent.

Audit: the previous dashboard gave the timer, metrics and controls similar emphasis; plan editing was distributed across dialogs. The Linux GTK/WebKit dependency also prevented Windows and macOS launch support.

Changes: a persistent Arabic navigation rail, larger timer typography, grouped daily tasks, three upcoming exams, subject priorities and difficulty tags, a full timetable workspace, focused subject forms, Gemini draft review, a filtered PDF library, and progress derived from real records. A single neutral surface ramp and green accent work in light and dark themes. Noto Sans Arabic, logical CSS properties, isolated mixed text, consistent Latin digits, shared control sizing, visible focus states and reduced-motion support improve readability.

The backend remains shared with the old application. Only trusted local UI receives QWebChannel access. Ministry pages and PDFs use a separate native browser profile with the built-in PDF viewer.

Validation: seven view templates and editor dialogs were rendered with real backend JSON in Node. Python tests cover persistence, timer token guards, weak notes, isolation of failed AI requests, report escaping and local PDFs. A browser screenshot attempt was blocked by sandbox socket restrictions; visual layout, native window behavior, Windows/macOS runtimes and their native packages still need a real desktop check. No screenshot or native-platform verification is claimed.

Design guidance adapted from **unslop by Damir Sokolovsky (@heydamir)**, CC BY 4.0. Source skill: `/home/ahmoodio/.agents/skills/unslop/SKILL.md`; layout, typography and RTL guidance were adapted for this app. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Daily planning update: each date has an expandable section, chronological study/break/exam rows, five prayer estimates, upcoming exam priorities, per-day controls and a date jump row. The selected day also shows priorities and prayer times beside its checklist. Time conflicts with preserved work are visible. Prayer times and budgets are shared between the deterministic planner and Gemini validation. Native macOS packaging includes a portable folder in a DMG; native builds remain pending a target build host.
