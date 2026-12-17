"""The supplied Zawity archive link and a local, persistent PDF library."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import tempfile
import threading
import uuid

ARCHIVE_URL = 'https://home.moe.gov.om/module.php?GetLang=en&m=zawity&CatID=2&g=2&y=2025-2026&t=%D8%A7%D9%84%D9%81%D8%B5%D9%84+%D8%A7%D9%84%D8%AF%D8%B1%D8%A7%D8%B3%D9%8A+%D8%A7%D9%84%D8%A3%D9%88%D9%84&s=&q='
ARCHIVE_YEAR = '2025-2026'
ARCHIVE_TERM = 'الفصل الدراسي الأول'
KINDS = {'paper':'أسئلة', 'answers':'نموذج إجابة'}


class ResourceLibrary:
    def __init__(self, root, subjects):
        self.root = Path(root)
        self.subjects = set(subjects)
        self.index = self.root/'library.json'
        self.lock = threading.RLock()
        self.warning = ''

    def records(self):
        with self.lock:
            try:
                data = json.loads(self.index.read_text(encoding='utf-8'))
                if not isinstance(data,list): raise ValueError('Invalid library')
            except FileNotFoundError:
                return []
            except (ValueError,TypeError):
                backup = self.index.with_name('library-damaged-'+uuid.uuid4().hex+'.json')
                self.index.rename(backup)
                self.warning = 'تعذّر قراءة المكتبة السابقة؛ حُفظت نسخة منها قبل بدء قائمة جديدة.'
                return []
            return [row for row in data if isinstance(row,dict)
                    and isinstance(row.get('id'),str) and isinstance(row.get('title'),str)
                    and isinstance(row.get('subject'),str) and row['subject'] in self.subjects
                    and isinstance(row.get('kind'),str) and row['kind'] in KINDS
                    and isinstance(row.get('year'),str)
                    and isinstance(row.get('filename'),str)
                    and re.fullmatch(r'[a-f0-9]{64}\.pdf',row['filename'])]

    def _save(self, rows):
        self.root.mkdir(parents=True,exist_ok=True)
        descriptor,name = tempfile.mkstemp(dir=self.root,prefix='.library-',suffix='.tmp')
        try:
            with os.fdopen(descriptor,'w',encoding='utf-8') as stream:
                json.dump(rows,stream,ensure_ascii=False,indent=2)
                stream.flush();os.fsync(stream.fileno())
            os.replace(name,self.index)
        finally:
            Path(name).unlink(missing_ok=True)

    def import_pdf(self, source, *, subject, title='', kind='paper', year=ARCHIVE_YEAR):
        if subject not in self.subjects or kind not in KINDS:
            raise ValueError('اختر المادة ونوع الملف.')
        if not re.fullmatch(r'\d{4}-\d{4}',year):
            raise ValueError('أدخل السنة بهذه الصيغة: 2025-2026')
        source = Path(source)
        files = self.root/'files'
        files.mkdir(parents=True,exist_ok=True)
        descriptor,name = tempfile.mkstemp(dir=files,prefix='.import-',suffix='.tmp')
        staging = Path(name)
        digest = hashlib.sha256()
        try:
            with os.fdopen(descriptor,'wb') as output, source.open('rb') as incoming:
                first = incoming.read(1024)
                if b'%PDF-' not in first:
                    raise ValueError('اختر ملف PDF صالحًا، وليس صفحة ويب محفوظة.')
                digest.update(first);output.write(first)
                while chunk := incoming.read(1024*1024):
                    digest.update(chunk);output.write(chunk)
            filename = digest.hexdigest()+'.pdf'
            with self.lock:
                rows = self.records()
                same = next((row for row in rows if (row['filename'],row['subject'],row['kind'],row['year']) ==
                             (filename,subject,kind,year)),None)
                # Keep our own copy; opening a paper never depends on Downloads.
                staging.replace(files/filename)
                if same: return same
                row = dict(id=uuid.uuid4().hex,subject=subject,title=(title.strip() or source.stem)[:200],
                           kind=kind,year=year,term=ARCHIVE_TERM,filename=filename,
                           imported_at=datetime.now(timezone.utc).isoformat(),practiced=False,
                           origin='local_import')
                rows.append(row);self._save(rows)
                return row
        finally:
            staging.unlink(missing_ok=True)

    def path_for(self, record_id):
        row = next((r for r in self.records() if r['id']==record_id),None)
        if row is None: raise ValueError('الملف غير موجود في المكتبة.')
        path = self.root/'files'/row['filename']
        if not path.is_file(): raise FileNotFoundError('نسخة PDF المحلية غير موجودة؛ أعد استيراد الملف.')
        return path

    def mark_practiced(self, record_id, practiced):
        with self.lock:
            rows = self.records()
            row = next((r for r in rows if r['id']==record_id),None)
            if row is None: raise ValueError('الملف غير موجود في المكتبة.')
            row['practiced'] = bool(practiced)
            self._save(rows)

    def set_source(self, record_id, url, origin='archive_download'):
        with self.lock:
            rows=self.records()
            record=next((row for row in rows if row['id']==record_id),None)
            if record is None:raise ValueError('الملف غير موجود في المكتبة.')
            record.update(source_url=url,origin=origin)
            self._save(rows)
            return record

    def remove(self, record_id):
        # Keep the PDF so that removing a list entry is reversible.
        with self.lock:
            rows = self.records()
            row = next((r for r in rows if r['id']==record_id),None)
            if row is None: raise ValueError('الملف غير موجود في المكتبة.')
            self._save([r for r in rows if r['id']!=record_id])
            return row

    def restore(self, row):
        with self.lock:
            rows = self.records()
            if not any(r['id']==row['id'] for r in rows):
                rows.append(row);self._save(rows)


def practice_task(schedule, state, subject, now):
    """Use a real writing/practice checklist task, never an invented curriculum item."""
    exam = next((e for e in schedule.events if e.kind=='exam' and e.subject==subject),None)
    if exam is None or now >= exam.start: return None
    phases = schedule.data.get('tailoring',{}).get('phases',{})
    candidates = [e for e in schedule.events if e.kind=='study' and not e.review_only
                  and e.subject==subject and phases.get(e.id)=='practice'
                  and e.id not in state.completed and e.end <= exam.start]
    return min(candidates,key=lambda e:(0 if e.start<=now<e.end else 1 if e.start>now else 2,
                                        abs((e.start-now).total_seconds()))) if candidates else None
