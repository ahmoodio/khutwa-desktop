"""Exercise the replan in real GTK controls using only temporary personal data."""
from argparse import Namespace
from datetime import datetime
from pathlib import Path
import json
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import StudyApp, GLib
from core import Schedule, State, ZONE

OUT = ROOT.parent / "work/replan-dec13"

def main():
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        schedule=Schedule(ROOT/"schedule.json")
        state=State(Path(folder)/"state.json",schedule)
        for event in schedule.events:
            if event.start.day==11 and event.is_work:
                state.mark(event.id,True,event.end)
        options=Namespace(preview_at="2026-12-12T20:00:00+04:00", state_dir=folder,
                          background=False, floating=False, smoke_test=False, capture=None,
                          preview_theme="dark", preview_view="focus", preview_width=1080,
                          quit_after=5, floating_capture=None, floating_xid_file=None)
        app=StudyApp(options)
        results=[];errors=[]
        def check():
            try:
                window=app.window
                assert not window.rows
                assert not window.agenda.get_first_child().get_activatable()
                assert "نُقلت" in window.plan_note.get_text()
                assert window.stat_values[2].get_text()=="٦ من ٨٦"
                assert app.lookup_action("pdf") and app.lookup_action("pdf-daily")
                assert (ROOT/"assets/study-plan-daily.pdf").is_file()
                results.append("past-day explanation, retained 6 of 86 curriculum sessions, two PDF actions")
                app.preview_now=datetime(2026,12,16,19,20,tzinfo=ZONE)
                window.go_today();app.tick()
                assert "لم يُحدد" in window.plan_note.get_text()
                assert "تثبيت إضافي" in window.mode_label.get_text()
                assert window.timer_label.get_text()=="45:00"
                event=schedule.at(app.now())
                assert event.review_only and event.subject=="M"
                before=window.analytics.total()
                window.mark_current()
                assert window.analytics.total()==before
                assert window.analytics.day(event.start.date(),app.now())["done"]==1
                assert window.analytics.streak(app.now())["today"]==1
                window.day_picker.set_selected(window.days.index(datetime(2026,12,13).date()))
                assert len(window.row_checks)==5
                window.go_today()
                results.append("Wednesday full-day, additional review timer and explicit credit, curriculum unchanged")
                app.options.capture=str(OUT/"replan-interface.png")
                GLib.timeout_add(450,app.capture)
                (OUT/"gui-validation.json").write_text(json.dumps({"passed":results},ensure_ascii=False,indent=2))
                print("REPLAN_GUI_OK",json.dumps(results,ensure_ascii=False),flush=True)
            except Exception:
                traceback.print_exc();errors.append(True)
            return False
        GLib.timeout_add(1000,check)
        code=app.run([sys.argv[0]])
        return 1 if code or errors else 0

if __name__=="__main__":
    raise SystemExit(main())
