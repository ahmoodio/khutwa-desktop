"""A shared, read-only timer view and guarded actions for the floating window."""
from core import ar, clock_text, countdown, date_text, duration_text
from progress import Progress


def snapshot(schedule, state, now, *, dark=True):
    current = schedule.at(now)
    upcoming = schedule.next(now)
    manual = state.manual
    event = schedule.by_id[manual.event_id] if manual else current
    work = bool(event and event.is_work)
    kind = "manual" if manual else event.kind if event else "waiting" if upcoming else "finished"
    token = "manual:" + manual.session_id if manual else "event:" + event.id if event else "waiting"
    if manual:
        remaining = manual.remaining(now)
        caption = "متوقف مؤقتًا" if manual.paused else "انتهت الجلسة · سجّل إنجازك" if not remaining else "المتبقي من جلسة التعويض"
        fraction = 1 - remaining / manual.duration
    elif event:
        remaining = max(0, (event.end - now).total_seconds())
        caption = "المتبقي من الاستراحة" if event.kind == "break" else "المتبقي حتى نهاية الامتحان" if event.kind == "exam" else "المتبقي من الجلسة"
        fraction = max(0, min(1, 1 - remaining / event.seconds))
    else:
        remaining = max(0, (upcoming.start - now).total_seconds()) if upcoming else 0
        caption = "حتى بداية الموعد القادم" if upcoming else "اكتملت مواعيد الخطة"
        fraction = 0 if upcoming else 1
    done = bool(work and (manual.confirmed if manual else event.id in state.completed))
    if manual and work and event.id in state.completed and not done:
        complete_label = "سجّل مراجعة إضافية"
    else:
        complete_label = "حُفظ الإنجاز ✓" if done else "تمت المراجعة"
    name = schedule.name(event) if event else schedule.name(upcoming) if upcoming else "خُطواتك محفوظة"
    topic = event.title if event and event.is_work else "خذ وقتك للراحة والصلاة" if event and event.kind == "break" else "بالتوفيق في امتحانك" if event else upcoming.title if upcoming else "يمكنك الرجوع إلى سجل إنجازك."
    mode = {"study": "جلستك الآن", "reserve": "وقت التعويض", "manual": "تعويض يدوي", "break": "الصلاة والراحة", "exam": "موعد الامتحان", "waiting": "خطوتك القادمة", "finished": "نهاية الخطة"}[kind]
    if event and event.review_only:
        mode += " · تثبيت إضافي"
    if manual and current:
        next_text = "في الجدول الآن: " + schedule.name(current) + " · حتى " + clock_text(current.end)
    elif upcoming:
        next_text = "التالي: " + schedule.name(upcoming) + " · " + clock_text(upcoming.start)
        if upcoming.start.date() != now.date():
            next_text += " · " + date_text(upcoming.start.date())
    else:
        next_text = "استرح. كل خطوة أنجزتها محفوظة."
    streak = Progress(schedule, state).streak(now)
    return {"schema": 1, "token": token, "kind": kind, "subject": name, "topic": topic,
            "pages": event.pages if event else upcoming.pages if upcoming else "",
            "mode": mode, "timer": countdown(remaining), "caption": caption,
            "range": duration_text(event.minutes) if manual else f"{clock_text(event.start)} إلى {clock_text(event.end)}" if event else clock_text(upcoming.start) if upcoming else "",
            "remaining": remaining, "fraction": fraction, "next": next_text,
            "can_complete": work and not done, "has_work": work, "complete_label": complete_label,
            "can_pause": bool(manual and remaining > 0), "manual": bool(manual),
            "pause_label": "استئناف" if manual and manual.paused else "إيقاف مؤقت",
            "streak": str(streak["current"]), "secured_today": bool(streak["today"]),
            "streak_label": "التزام اليوم محفوظ" if streak["today"] else "خطوة واحدة تبدأ بها اليوم",
            "dark": dark, "above": state.data["floating_above"], "enabled": state.data["floating_enabled"]}


def session_command(schedule, state, now, action, token):
    """Never credit the next session for a click on a stale floating window."""
    view = snapshot(schedule, state, now)
    if token != view["token"]:
        return False, "تغيّر الموعد؛ حدّثنا المؤقت إلى الجلسة الحالية."
    if action == "complete":
        if not view["can_complete"]:
            return False, "هذه الجلسة محفوظة بالفعل أو ليست جلسة مذاكرة."
        manual = state.manual
        event = schedule.by_id[manual.event_id] if manual else schedule.at(now)
        if manual and event.id in state.completed and event.kind == "study":
            state.record_manual_review(now)
        else:
            state.mark(event.id, True, now)
            if manual:
                manual.confirmed = True
                state.save()
        return True, "حُفظ إنجازك. خطوة أخرى إلى الأمام."
    if action == "pause":
        if not view["can_pause"]:
            return False, "الإيقاف المؤقت متاح لجلسات التعويض."
        manual = state.manual
        manual.resume(now) if manual.paused else manual.pause(now)
        state.save()
        return True, "استأنفت جلستك." if not manual.paused else "توقفت جلستك مؤقتًا."
    return False, "هذا الإجراء غير متاح."
