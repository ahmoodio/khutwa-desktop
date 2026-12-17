"""Subject badges, live exam countdowns and bounded weak-topic rescheduling."""
from dataclasses import replace
from datetime import timedelta
from core import ar


def subject_badges(schedule, code):
    subject = schedule.subjects[code]
    rank = subject.get('hardness_rank')
    bits = [f'ترتيب الصعوبة {rank}/5 · 1 الأصعب'] if rank else []
    bits.append('أولوية عالية' if subject.get('priority') == 'high' else 'أولوية قياسية')
    return ' · '.join(bits)


def exam_countdown(exam, now):
    if now >= exam.end:
        return 'انتهى الامتحان'
    if now >= exam.start:
        return 'الامتحان جارٍ'
    minutes = max(1, int((exam.start-now).total_seconds()+59)//60)
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    return f'باقي {days} ي · {hours} س · {minutes} د' if days else f'باقي {hours} س · {minutes} د'


class WeakReviewPlanner:
    """Only fill explicit reserve slots; never move exams or planned lessons."""
    def __init__(self, schedule, state):
        self.schedule, self.state = schedule, state
        self.slots = {e.id:e for e in schedule.events
                      if e.kind == 'reserve'}
        self.exams = {e.subject:e for e in schedule.events if e.kind == 'exam'}
        self.waiting = []

    def refresh(self, now):
        schedule, state = self.schedule, self.state
        raw = state.data.get('weak_assignments', {})
        raw = raw if isinstance(raw, dict) else {}
        weak = {key for key,review in state.reviews.items()
                if review['confidence'] in ('review','difficult')
                and key in schedule.by_id and key not in self.slots
                and schedule.by_id[key].subject in self.exams
                and self.exams[schedule.by_id[key].subject].start > now}
        assignments = {}
        for slot_id, source_id in raw.items():
            source = schedule.by_id.get(source_id) if isinstance(source_id,str) else None
            if slot_id not in self.slots or not source or source_id in self.slots or source.kind != 'study':
                continue
            slot = self.slots[slot_id]
            if slot_id in state.completed:
                assignments[slot_id]=source_id
                continue
            exam = self.exams.get(source.subject)
            if not exam or slot.end > exam.start:
                continue
            if slot_id in state.completed or slot.start < now or source_id in weak:
                assignments[slot_id] = source_id
        scheduled = {source for slot,source in assignments.items()
                     if self.slots[slot].end > now and slot not in state.completed}
        order = sorted(weak-scheduled, key=lambda key:(
            self.exams[schedule.by_id[key].subject].start,
            schedule.subjects[schedule.by_id[key].subject].get('hardness_rank') or 99,
            schedule.by_id[key].start,key))
        self.waiting = [key for key,review in state.reviews.items()
                        if review['confidence'] in ('review','difficult') and key in schedule.by_id
                        and key not in schedule.retired_work_ids and key not in self.slots
                        and schedule.by_id[key].subject not in self.exams
                        and not schedule.subjects[schedule.by_id[key].subject].get('archived')]
        for source_id in order:
            source = schedule.by_id[source_id]
            slot = next((slot for slot in self.slots.values()
                         if slot.id not in assignments and slot.id not in state.completed
                         and slot.start >= now and slot.end <= self.exams[source.subject].start),None)
            if slot:
                assignments[slot.id] = source_id
            else:
                self.waiting.append(source_id)
        replacements = {}
        for slot_id,source_id in assignments.items():
            source = schedule.by_id[source_id]
            writing = schedule.subjects[source.subject].get('study_mode') == 'writing_only'
            minutes=self.slots[slot_id].minutes
            first=max(1,round(minutes*(.15 if writing else .5)))
            second=max(1,round(minutes*(.6 if writing else .35)))
            last=max(1,minutes-first-second)
            replacements[slot_id] = replace(self.slots[slot_id], kind='study', subject=source.subject,
                title=('تثبيت الكتابة: ' if writing else 'إعادة قراءة: ')+source.title, pages=source.pages, review_only=True,
                target=(ar(first)+' د: خطّط لإجابة؛ '+ar(second)+' د: اكتبها؛ '+ar(last)+' د: صحّح التنظيم والوضوح والإملاء والترقيم. تأكيد الإنجاز يغلق الطلب.' if writing else
                        ar(first)+' د: أعد قراءة الموضع الضعيف من الكتاب؛ '+ar(second)+' د: حل سؤالًا وصحّحه؛ '+ar(last)+' د: استرجاع بلا كتاب. تأكيد الإنجاز يغلق طلب إعادة القراءة.'))
        events = tuple(replacements.get(e.id,self.slots.get(e.id,e)) for e in schedule.events)
        changed = events != schedule.events
        if changed:
            schedule.events = events
            schedule.by_id.update({e.id:e for e in events})
        if assignments != raw:
            state.data['weak_assignments'] = assignments
            state.revision += 1
            state.save()
        return changed
