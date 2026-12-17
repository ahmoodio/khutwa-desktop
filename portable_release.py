"""Fresh distribution timetable generated only from the shipped template."""
from datetime import datetime,date,time
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import tempfile
from daily_planner import rebuild
from plan_store import PlanStore


def fresh_plan(root):
    root=Path(root)
    template=json.loads((root/'schedule.json').read_text(encoding='utf-8'))
    start=datetime.combine(date.fromisoformat(template['start_date']),time(),ZoneInfo(template['timezone']))
    with tempfile.TemporaryDirectory(prefix='khutwa-factory-') as temporary:
        return rebuild(template,PlanStore(root/'schedule.json',temporary),now=start)
