"""Transparent progress and streaks based on explicit, dated study records."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from core import ZONE, ar, date_text

BADGE_GROUPS = {"plan": "إنجاز الخطة", "consistency": "الالتزام", "subjects": "المواد", "review": "المراجعة والفهم"}


@dataclass(frozen=True)
class Badge:
    key: str
    title: str
    requirement: str
    icon: str
    group: str
    metric: str
    target: int
    unit: str


BADGES = (
    Badge("first", "البداية", "أول جلسة مكتملة", "flag-symbolic", "plan", "sessions", 1, "جلسات"),
    Badge("five", "خمس خطوات", "إنجاز ٥ جلسات من الخطة", "emblem-ok-symbolic", "plan", "sessions", 5, "جلسات"),
    Badge("ten", "عشر خطوات", "إنجاز ١٠ جلسات من الخطة", "emblem-ok-symbolic", "plan", "sessions", 10, "جلسات"),
    Badge("twenty_five", "خمس وعشرون خطوة", "إنجاز ٢٥ جلسة من الخطة", "starred-symbolic", "plan", "sessions", 25, "جلسات"),
    Badge("fifty", "خمسون خطوة", "إنجاز ٥٠ جلسة من الخطة", "starred-symbolic", "plan", "sessions", 50, "جلسات"),
    Badge("quarter", "ربع الطريق", "إنجاز ربع المقرر وفق أوزان المهام الأصلية", "media-playlist-consecutive-symbolic", "plan", "plan_percent", 25, "٪"),
    Badge("half", "منتصف الطريق", "إنجاز نصف المقرر وفق أوزان المهام الأصلية", "media-playlist-consecutive-symbolic", "plan", "plan_percent", 50, "٪"),
    Badge("three_quarters", "اقتربت من النهاية", "إنجاز ثلاثة أرباع المقرر وفق أوزان المهام الأصلية", "emblem-ok-symbolic", "plan", "plan_percent", 75, "٪"),
    Badge("plan_complete", "المقرر مكتمل", "إنجاز جميع جلسات المقرر الأصلية", "emblem-default-symbolic", "plan", "plan_percent", 100, "٪"),
    Badge("whole_day", "يوم من الخطة مكتمل", "إنجاز جميع جلسات المذاكرة ليوم واحد من الخطة", "x-office-calendar-symbolic", "plan", "whole_day", 1, "جلسات"),
    Badge("three", "خطوة ثابتة", "٣ أيام دراسة متتالية", "weather-clear-symbolic", "consistency", "best_streak", 3, "أيام"),
    Badge("five_streak", "خمسة أيام ثابتة", "٥ أيام دراسة متتالية", "weather-clear-symbolic", "consistency", "best_streak", 5, "أيام"),
    Badge("seven", "أسبوع التزام", "٧ أيام دراسة متتالية", "starred-symbolic", "consistency", "best_streak", 7, "أيام"),
    Badge("fourteen", "أسبوعان من الالتزام", "١٤ يوم دراسة متتاليًا", "starred-symbolic", "consistency", "best_streak", 14, "أيام"),
    Badge("five_days", "خمس عودات", "مذاكرة مسجّلة في ٥ أيام، ولو كانت متفرقة", "view-refresh-symbolic", "consistency", "active_days", 5, "أيام"),
    Badge("ten_days", "عشر عودات", "مذاكرة مسجّلة في ١٠ أيام، ولو كانت متفرقة", "view-refresh-symbolic", "consistency", "active_days", 10, "أيام"),
    Badge("subject", "مادة مكتملة", "إنجاز كل جلسات المقرر لمادة واحدة", "emblem-default-symbolic", "subjects", "finished_subjects", 1, "مواد"),
    Badge("three_subjects", "ثلاث مواد مكتملة", "إنجاز كل جلسات المقرر لثلاث مواد", "emblem-default-symbolic", "subjects", "finished_subjects", 3, "مواد"),
    Badge("all_subjects_started", "خطوة في كل مادة", "إنجاز جلسة واحدة على الأقل في كل مادة", "view-grid-symbolic", "subjects", "started_subjects", 0, "مواد"),
    Badge("first_review", "عودة للتثبيت", "تأكيد مراجعة إضافية من الجدول أو مؤقت التعويض", "view-refresh-symbolic", "review", "extra_reviews", 1, "مراجعات"),
    Badge("five_reviews", "مراجعة تبني الفهم", "تأكيد ٥ مراجعات إضافية من الجدول أو مؤقت التعويض", "view-refresh-symbolic", "review", "extra_reviews", 5, "مراجعات"),
    Badge("first_note", "أول ملاحظة", "حفظ ملاحظة مفيدة في تفاصيل جلسة", "document-edit-symbolic", "review", "notes", 1, "ملاحظات"),
    Badge("five_notes", "دفتر التثبيت", "حفظ ملاحظات في ٥ جلسات مختلفة", "document-edit-symbolic", "review", "notes", 5, "ملاحظات"),
    Badge("five_ratings", "أعرف مواضع فهمي", "تقييم فهمك في ٥ جلسات، بأي تقييم صادق", "dialog-information-symbolic", "review", "ratings", 5, "جلسات"),
)


class Progress:
    def __init__(self, schedule, state):
        self.schedule, self.state = schedule, state
        self.all_study = tuple(e for e in schedule.events if e.kind == "study" and e.id not in schedule.retired_work_ids)
        # Adding reinforcement must not reduce already-earned curriculum progress.
        self.catalog = schedule.progress_catalog
        self.study = (tuple(schedule.by_id[row["event_id"]] for row in self.catalog) if self.catalog is not None
                      else tuple(e for e in self.all_study if not e.review_only))
        self.planned_days = {e.start.date() for e in self.all_study}
        self.planned_days.update(date.fromisoformat(day) for day in schedule.data.get("history_study_days", []))

    def records(self, now):
        result = []
        for key, record in self.state.activity.items():
            event = self.schedule.by_id[record["event_id"]]
            instant = datetime.fromisoformat(record["at"]).astimezone(ZONE)
            if event.kind == "study" and instant <= now:
                result.append({**record, "key": key, "time": instant, "event": event})
        return sorted(result, key=lambda record: record["time"], reverse=True)

    def day_counts(self, now):
        return Counter(record["time"].date() for record in self.records(now))

    def streak(self, now):
        today = now.astimezone(ZONE).date()
        counts = self.day_counts(now)
        # Scheduled study days matter; rest/exam-only days are neutral.
        days = sorted(d for d in self.planned_days | set(counts) if d <= today)
        best = run = 0
        for day in days:
            run = run + 1 if counts[day] else 0
            best = max(best, run)
        current = 0
        for day in reversed(days):
            if day == today and not counts[day]:
                continue  # Today is still available, so yesterday's run remains.
            if not counts[day]:
                break
            current += 1
        return {"current": current, "best": best, "today": counts[today],
                "active_days": len(counts), "counts": counts}

    def day(self, day, now):
        tasks = self.day_tasks(day)
        done = [e for e in tasks if e.id in self.state.completed]
        total = sum(e.minutes for e in tasks)
        finished = sum(e.minutes for e in done)
        return {"tasks": len(tasks), "done": len(done), "minutes": total,
                "done_minutes": finished, "remaining_minutes": total - finished,
                "fraction": finished / total if total else 0,
                "recorded": self.day_counts(now)[day]}

    def day_tasks(self, day):
        historical = self.schedule.data.get("historical_day_tasks", {}).get(day.isoformat())
        return ([self.schedule.by_id[key] for key in historical] if historical is not None
                else [e for e in self.all_study if e.start.date() == day])

    def credit_rows(self):
        if self.catalog is None:
            return [(e, e.minutes, float(e.id in self.state.completed)) for e in self.study]
        rows = []
        for item in self.catalog:
            event = self.schedule.by_id[item["event_id"]]
            fraction = (1.0 if event.id in self.state.completed else
                        min(1.0, sum(part["share"] for part in item["components"] if part["event_id"] in self.state.completed)))
            if abs(fraction - 1) < 1e-8:
                fraction = 1.0
            rows.append((event, item["weight"], fraction))
        return rows

    def subjects(self):
        results = {}
        for code, subject in self.schedule.subjects.items():
            if code == "R" or subject.get("archived"):
                continue
            rows = [row for row in self.credit_rows() if row[0].subject == code]
            total = sum(weight for _, weight, _ in rows)
            minutes = sum(weight * fraction for _, weight, fraction in rows)
            results[code] = {"name": subject["name"], "total": len(rows), "done": sum(fraction == 1 for _, _, fraction in rows),
                             "minutes": total, "done_minutes": minutes,
                             "fraction": minutes / total if total else 0}
        return results

    def total(self):
        rows = self.credit_rows()
        minutes = sum(weight for _, weight, _ in rows)
        done_minutes = sum(weight * fraction for _, weight, fraction in rows)
        return {"done": sum(fraction == 1 for _, _, fraction in rows), "total": len(rows), "minutes": minutes,
                "done_minutes": done_minutes, "fraction": done_minutes / minutes if minutes else 0}

    def badge_states(self, now):
        """Derive every milestone from existing data without writing or migrating it."""
        totals = self.total()
        streak = self.streak(now)
        subjects = [s for s in self.subjects().values() if s["total"]]
        days = []
        for day in sorted(self.planned_days):
            tasks = self.day_tasks(day)
            if not tasks:
                continue
            done = sum(e.id in self.state.completed for e in tasks)
            days.append((done / len(tasks), done, len(tasks), day))
        best_day = max(days, key=lambda item: (item[0], item[1]), default=None)
        values = {
            "sessions": sum(self.schedule.by_id[key].kind == "study" for key in self.state.completed), "plan_percent": totals["fraction"] * 100,
            "best_streak": streak["best"], "active_days": streak["active_days"],
            "finished_subjects": sum(s["done"] == s["total"] for s in subjects),
            "started_subjects": sum(s["done_minutes"] > 0 for s in subjects),
            "extra_reviews": sum(r["kind"] == "review" or r["event"].review_only for r in self.records(now)),
            "notes": sum(bool(r["note"].strip()) for r in self.state.reviews.values()),
            "ratings": sum(r["confidence"] != "unset" for r in self.state.reviews.values()),
            "whole_day": best_day[1] if best_day else 0,
        }
        states = []
        for badge in BADGES:
            value, target = values[badge.metric], badge.target
            if badge.metric == "started_subjects":
                target = len(subjects)
            elif badge.metric == "whole_day":
                target = best_day[2] if best_day else 0
            earned = bool(target and value >= target)
            fraction = min(1, value / target) if target else 0
            if badge.metric == "plan_percent":
                # Floor avoids displaying the target percentage before it is earned.
                progress_text = ar(int(value)) + "٪ من الخطة · الهدف " + ar(target) + "٪"
                detail = "نسبة الخطة الحالية موزونة بالدقائق المقدّرة؛ الإنجازات السابقة محفوظة في السجل، والاحتياط خارج النسبة." if self.schedule.data.get("tailoring") else "أوزان المقرر الأصلية ثابتة لحفظ تقدمك. إنجاز جزء من مهمة مقسمة يضيف حصته فقط؛ لا يعني ذلك قياس وقت التركيز الفعلي."
            else:
                progress_text = ar(min(value, target)) + " من " + ar(target) + " " + badge.unit
                detail = badge.requirement
            if badge.metric == "whole_day" and best_day:
                detail += " · الأقرب: " + date_text(best_day[3]) + ". يمكن إنجاز جلساته بالتعويض أيضًا."
            elif badge.metric == "best_streak":
                detail += ". تُستخدم أطول سلسلة محفوظة؛ أيام بلا مذاكرة مجدولة محايدة."
            states.append({"badge": badge, "value": value, "target": target,
                           "fraction": fraction, "earned": earned,
                           "progress_text": progress_text, "detail": detail})
        return states

    def earned_badges(self, now):
        return {item["badge"].key for item in self.badge_states(now) if item["earned"]}

    def revisit(self, now):
        """Use explicit weak points and missed work; nearer exams come first."""
        exams = {e.subject: e for e in self.schedule.events if e.kind == "exam"}
        candidates = []
        candidates_by_id = {e.id: e for e in self.all_study}
        for key in self.state.reviews:
            if key not in self.schedule.retired_work_ids or self.schedule.data.get("tailoring"):
                candidates_by_id[key] = self.schedule.by_id[key]
        for event in candidates_by_id.values():
            exam = exams.get(event.subject)
            if exam is None:
                continue
            if exam and exam.start <= now:
                continue
            confidence = self.state.reviews.get(event.id, {}).get("confidence", "unset")
            missed = event.end <= now and event.id not in self.state.completed
            flagged = confidence in {"review", "difficult"}
            if missed or flagged:
                reason = "يحتاج تثبيتًا" if confidence == "difficult" else "للمراجعة" if flagged else "جلسة للتعويض"
                candidates.append((event, reason))
        return sorted(candidates, key=lambda row: (
            exams[row[0].subject].start,
            0 if self.state.reviews.get(row[0].id, {}).get("confidence") == "difficult" else 1,
            row[0].start))

    def recommendation(self, now):
        current = self.schedule.at(now)
        if current and current.kind == "study" and current.id not in self.state.completed:
            return current, "هذه جلستك الآن"
        pending = self.revisit(now)
        if pending:
            return pending[0]
        next_work = next((e for e in self.all_study if e.start > now and e.id not in self.state.completed), None)
        return (next_work, "استعد للجلسة القادمة") if next_work else (None, "كل خطوة أنجزتها محفوظة")
