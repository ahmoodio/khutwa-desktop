"""Schedule and timer logic. No GUI dependencies; all times are timezone-aware."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import math
import os
import tempfile
import shutil
import uuid

ZONE = ZoneInfo("Asia/Muscat")
APP_ID = "local.om.StudyTimer"
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")


def ar(value) -> str:
    return str(value).translate(AR_DIGITS)


def clock_text(value: datetime) -> str:
    return ar(value.astimezone(ZONE).strftime("%H:%M"))


def date_text(value: date) -> str:
    return f"{DAYS[value.weekday()]} {ar(value.day)} {MONTHS[value.month - 1]}"


def countdown(seconds: float) -> str:
    seconds = max(0, math.ceil(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def duration_text(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    if h and m:
        return f"{ar(h)} س و{ar(m)} د"
    return f"{ar(h)} س" if h else f"{ar(m)} د"


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    subject: str | None
    title: str
    pages: str
    target: str
    start: datetime
    end: datetime
    slot: int | None = None
    task_id: str | None = None
    review_only: bool = False

    @property
    def seconds(self):
        return int((self.end - self.start).total_seconds())

    @property
    def minutes(self):
        return self.seconds // 60

    @property
    def is_work(self):
        return self.kind in ("study", "reserve")


class Schedule:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text(encoding="utf-8"))
        if self.data.get("schema_version") != 1:
            raise ValueError("Unsupported schedule version")
        self.id = self.data["id"]
        self.subjects = self.data["subjects"]
        self.zone = ZoneInfo(self.data["timezone"])
        self.start_date = date.fromisoformat(self.data["start_date"])
        self.end_date = date.fromisoformat(self.data["end_date"])
        self.events = tuple(sorted((Event(**{**row,
            "start": datetime.fromisoformat(row["start"]).astimezone(self.zone),
            "end": datetime.fromisoformat(row["end"]).astimezone(self.zone),
        }) for row in self.data["events"]), key=lambda e: e.start))
        self.by_id = {e.id: e for e in self.events}
        if len(self.by_id) != len(self.events):
            raise ValueError("Duplicate event IDs")
        self.archived_events = tuple(Event(**{**row,
            "start": datetime.fromisoformat(row["start"]).astimezone(self.zone),
            "end": datetime.fromisoformat(row["end"]).astimezone(self.zone),
        }) for row in self.data.get("archived_events", []))
        for event in self.archived_events:
            if event.id in self.by_id or event.start >= event.end:
                raise ValueError("Invalid or duplicate archived event")
            self.by_id[event.id] = event
        self.retired_work_ids = set(self.data.get("retired_work_ids", []))
        self.progress_catalog = self.data.get("progress_catalog")
        if self.progress_catalog is not None:
            seen = set()
            for row in self.progress_catalog:
                original = self.by_id[row["event_id"]]
                if original.id in seen or original.kind != "study" or original.review_only or row["weight"] <= 0:
                    raise ValueError("Invalid curriculum credit catalog")
                seen.add(original.id)
                parts = row["components"]
                if parts and abs(sum(part["share"] for part in parts) - 1) > 1e-8:
                    raise ValueError("Curriculum shares must sum to one")
                for part in parts:
                    target = self.by_id[part["event_id"]]
                    if target.kind != "study" or target.subject != original.subject or not 0 < part["share"] <= 1:
                        raise ValueError("Invalid curriculum credit component")
        for i, event in enumerate(self.events):
            if event.start >= event.end or event.kind not in {"study", "reserve", "break", "exam"}:
                raise ValueError(f"Invalid event: {event.id}")
            if i and self.events[i - 1].end > event.start:
                raise ValueError(f"Overlapping events: {event.id}")
        self._starts = [e.start for e in self.events]

    def at(self, now: datetime) -> Event | None:
        if now.tzinfo is None:
            raise ValueError("A timezone-aware datetime is required")
        index = bisect_right(self._starts, now) - 1
        event = self.events[index] if index >= 0 else None
        return event if event and now < event.end and event.id not in self.retired_work_ids else None

    def next(self, now: datetime, *, work_only=False) -> Event | None:
        return next((e for e in self.events if e.start > now and e.id not in self.retired_work_ids
                     and (not work_only or e.is_work)), None)

    def next_exam(self, now: datetime) -> Event | None:
        return next((e for e in self.events if e.kind == "exam" and e.end > now), None)

    def on(self, day: date):
        return tuple(e for e in self.events if e.start.date() == day)

    def name(self, event: Event):
        return self.subjects[event.subject]["name"] if event.subject else event.title

    def description(self, event: Event):
        if event.is_work:
            return f"{self.name(event)} · {event.title}\n{event.pages}\nالهدف: {event.target}"
        return event.title


@dataclass
class ManualTimer:
    event_id: str
    duration: int
    deadline: datetime | None
    paused_remaining: float | None = None
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    confirmed: bool = False

    @classmethod
    def start(cls, event: Event, now: datetime):
        if not event.is_work:
            raise ValueError("Only study and reserve sessions can be started manually")
        return cls(event.id, event.seconds, now + timedelta(seconds=event.seconds))

    @property
    def paused(self):
        return self.deadline is None

    def remaining(self, now: datetime):
        raw = self.paused_remaining if self.paused else (self.deadline - now).total_seconds()
        return max(0.0, min(float(self.duration), float(raw or 0)))

    def pause(self, now: datetime):
        if not self.paused:
            self.paused_remaining = self.remaining(now)
            self.deadline = None

    def resume(self, now: datetime):
        if self.paused:
            self.deadline = now + timedelta(seconds=self.paused_remaining or 0)
            self.paused_remaining = None

    def to_json(self):
        return {"event_id": self.event_id, "duration": self.duration,
                "deadline": self.deadline.isoformat() if self.deadline else None,
                "paused_remaining": self.paused_remaining, "session_id": self.session_id,
                "confirmed": self.confirmed}

    @classmethod
    def from_json(cls, data, schedule: Schedule):
        if not isinstance(data, dict) or data.get("event_id") not in schedule.by_id:
            return None
        try:
            event = schedule.by_id[data["event_id"]]
            deadline = datetime.fromisoformat(data["deadline"]) if data.get("deadline") else None
            paused = data.get("paused_remaining")
            if not event.is_work or (deadline and deadline.tzinfo is None):
                return None
            if deadline is None and (not isinstance(paused, (int, float)) or paused < 0 or not math.isfinite(paused)):
                return None
            session_id = data.get("session_id")
            if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
                session_id = uuid.uuid4().hex
            return cls(event.id, event.seconds, deadline, paused, session_id, data.get("confirmed") is True)
        except (ValueError, TypeError, KeyError):
            return None


class State:
    """One atomic local file. A damaged file is preserved before recovery."""
    def __init__(self, path: Path, schedule: Schedule):
        self.path = Path(path)
        self.schedule = schedule
        self.warning = None
        self.needs_backup = False
        self.revision = 0
        defaults = {"schema_version": 2, "schedule_id": schedule.id, "completed": [],
                    "notifications": True, "sound": True, "background": True,
                    "announced": [], "manual": None, "activity": {}, "reviews": {},
                    "floating_enabled": False, "floating_above": True, "theme": "system",
                    "weak_assignments": {}}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("State must be an object")
            if raw.get("schedule_id") == schedule.id:
                defaults.update({k: raw[k] for k in defaults if k in raw})
                self.needs_backup = raw.get("schema_version", 1) == 1
            else:
                defaults.update({k: raw[k] for k in ("notifications", "sound", "background") if isinstance(raw.get(k), bool)})
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.warning = "تعذّر قراءة سجل الإنجاز السابق؛ حُفظت نسخة منه وبدأ سجل جديد."
            try:
                self.path.rename(self.path.with_name("state-damaged-" + datetime.now().strftime("%Y%m%d%H%M%S") + ".json"))
            except OSError:
                pass
        self.data = defaults
        if self.data.get("theme") not in ("system", "light", "dark"):
            self.data["theme"] = "system"
        if not isinstance(self.data.get("weak_assignments"), dict):
            self.data["weak_assignments"] = {}
        self.data["schema_version"] = 2
        completed = defaults.get("completed")
        self.completed = {i for i in completed if isinstance(i, str) and i in schedule.by_id and schedule.by_id[i].is_work} if isinstance(completed, list) else set()
        announced = defaults.get("announced")
        self.announced = {i for i in announced if isinstance(i, str)} if isinstance(announced, list) else set()
        self.manual = ManualTimer.from_json(defaults.get("manual"), schedule)
        self.activity = {}
        raw_activity = defaults.get("activity")
        for key, entry in (raw_activity.items() if isinstance(raw_activity, dict) else []):
            try:
                event = schedule.by_id[entry["event_id"]]
                instant = datetime.fromisoformat(entry["at"])
                kind = entry["kind"]
                if not isinstance(key, str) or len(key) > 256 or not event.is_work or not instant.tzinfo:
                    continue
                if kind not in ("completion", "review"):
                    continue
                if kind == "completion" and (event.id not in self.completed or key != "complete:" + event.id):
                    continue
                self.activity[key] = {"event_id": event.id, "at": instant.astimezone(ZONE).isoformat(), "kind": kind}
            except (KeyError, TypeError, ValueError):
                continue
        self.reviews = {}
        raw_reviews = defaults.get("reviews")
        for key, entry in (raw_reviews.items() if isinstance(raw_reviews, dict) else []):
            if key in schedule.by_id and schedule.by_id[key].kind == "study" and isinstance(entry, dict):
                confidence = entry.get("confidence", "unset")
                note = entry.get("note", "")
                if confidence in {"unset", "secure", "review", "difficult"} and isinstance(note, str):
                    self.reviews[key] = {"confidence": confidence, "note": note[:1200]}
        for key in ("notifications", "sound", "background", "floating_enabled", "floating_above"):
            if not isinstance(self.data.get(key), bool):
                self.data[key] = key != "floating_enabled"

    def save(self):
        self.data.update(completed=sorted(self.completed), announced=sorted(self.announced),
                         manual=self.manual.to_json() if self.manual else None,
                         activity=self.activity, reviews=self.reviews)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.needs_backup and self.path.exists():
            backup = self.path.with_name("state-before-v2.json")
            if not backup.exists():
                shutil.copy2(self.path, backup)
            self.needs_backup = False
        name = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".state-", delete=False) as stream:
                name = stream.name
                json.dump(self.data, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            if name and os.path.exists(name):
                os.unlink(name)

    def mark(self, event_id: str, completed: bool, now: datetime | None = None):
        event = self.schedule.by_id[event_id]
        if not event.is_work:
            raise ValueError("Only work sessions can be marked complete")
        if completed:
            if event_id not in self.completed:
                instant = now or datetime.now(ZONE)
                if instant.tzinfo is None:
                    raise ValueError("An aware completion time is required")
                self.activity["complete:" + event_id] = {"event_id": event_id, "at": instant.astimezone(ZONE).isoformat(), "kind": "completion"}
            self.completed.add(event_id)
            # Explicitly finishing a planned re-read resolves its source request.
            assignments = self.data.get("weak_assignments", {})
            source_id = assignments.get(event_id)
            if isinstance(source_id, str) and source_id in self.reviews:
                self.reviews[source_id] = {**self.reviews[source_id], "confidence": "secure"}
            if event_id in self.reviews and self.reviews[event_id]["confidence"] in {"review", "difficult"}:
                self.reviews[event_id] = {**self.reviews[event_id], "confidence": "secure"}
        else:
            self.completed.discard(event_id)
            self.activity.pop("complete:" + event_id, None)
            source_id = self.data.get("weak_assignments", {}).get(event_id)
            if isinstance(source_id, str) and source_id in self.reviews:
                self.reviews[source_id] = {**self.reviews[source_id], "confidence": "difficult"}
        self.revision += 1
        self.save()

    def record_manual_review(self, now: datetime):
        """A completed extra review is explicitly confirmed, once per timer run."""
        if not self.manual or now.tzinfo is None:
            raise ValueError("A manual review and aware time are required")
        event = self.schedule.by_id[self.manual.event_id]
        if event.kind != "study" or event.id not in self.completed:
            raise ValueError("Mark the original study task complete first")
        if self.manual.confirmed:
            return False
        key = "review:" + self.manual.session_id
        if key in self.activity:
            return False
        self.activity[key] = {"event_id": event.id, "at": now.astimezone(ZONE).isoformat(), "kind": "review"}
        self.manual.confirmed = True
        source_id = self.review_source(event.id)
        if source_id in self.reviews:
            self.reviews[source_id] = {**self.reviews[source_id], "confidence": "secure"}
        self.revision += 1
        self.save()
        return True

    def review_source(self, event_id):
        source = self.data.get("weak_assignments", {}).get(event_id)
        return source if isinstance(source,str) and source in self.schedule.by_id else event_id

    def review_for(self, event_id):
        return self.reviews.get(self.review_source(event_id), {})

    def set_review(self, event_id: str, confidence: str, note: str):
        event_id = self.review_source(event_id)
        if self.schedule.by_id[event_id].kind != "study" or confidence not in {"unset", "secure", "review", "difficult"}:
            raise ValueError("Invalid review")
        self.reviews[event_id] = {"confidence": confidence, "note": note[:1200]}
        self.revision += 1
        self.save()


@dataclass(frozen=True)
class Notice:
    key: str
    title: str
    body: str


class Alerts:
    """Current transitions only: wake/restart never replays old sessions."""
    def __init__(self, schedule: Schedule, state: State):
        self.schedule, self.state = schedule, state
        self.previous: Event | None = None

    @staticmethod
    def key(event, phase):
        # Keep task identity for progress, but notify again at a rescheduled time.
        return f"{event.id}@{event.start.isoformat()}:{phase}"

    def poll(self, now: datetime) -> list[Notice]:
        event = self.schedule.at(now)
        upcoming = self.schedule.next(now)
        candidates = []
        if event:
            prefix = "حان موعد الامتحان" if event.kind == "exam" else "وقت الراحة" if event.kind == "break" else "حان وقت المذاكرة"
            if event != self.previous:
                body = self.schedule.description(event) + f"\nحتى {clock_text(event.end)}"
                next_work = self.schedule.next(now, work_only=True)
                if event.kind == "break" and next_work and next_work.start.date() == now.astimezone(ZONE).date():
                    body += f"\nبعدها: {self.schedule.name(next_work)} · {next_work.pages} · {clock_text(next_work.start)}"
                candidates.append(Notice(self.key(event, "start"), prefix, body))
            remaining = (event.end - now).total_seconds()
            if event.is_work and 0 < remaining <= 300:
                candidates.append(Notice(self.key(event, "five"), "تبقّت ٥ دقائق", self.schedule.name(event) + " · اختتم التطبيق وسجّل الأخطاء."))
            if event.kind == "break" and upcoming and 0 < (upcoming.start - now).total_seconds() <= 300:
                candidates.append(Notice(self.key(upcoming, "soon"), "استعدّ للجلسة التالية", self.schedule.description(upcoming)))
        elif self.previous and 0 <= (now - self.previous.end).total_seconds() < 120:
            body = "استرح الآن. " + (f"التالي: {self.schedule.name(upcoming)} · {date_text(upcoming.start.date())} {clock_text(upcoming.start)}" if upcoming else "اكتملت مواعيد الخطة.")
            candidates.append(Notice(self.key(self.previous, "end"), "انتهت جلسات هذا الوقت", body))
        if not event and upcoming:
            seconds = (upcoming.start - now).total_seconds()
            threshold = 1800 if upcoming.kind == "exam" else 300
            if 0 < seconds <= threshold:
                candidates.append(Notice(self.key(upcoming, "soon"), "اقترب موعد الامتحان" if upcoming.kind == "exam" else "اقتربت المذاكرة",
                    self.schedule.description(upcoming) + f"\nتبدأ الساعة {clock_text(upcoming.start)}"))
        self.previous = event
        result = []
        changed = False
        for notice in candidates:
            if notice.key not in self.state.announced:
                self.state.announced.add(notice.key)
                changed = True
                if self.state.data["notifications"]:
                    result.append(notice)
        if changed:
            self.state.save()
        return result
