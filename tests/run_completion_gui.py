"""Exercise the new schedule and preserved progress using isolated native GTK state."""
from argparse import Namespace
from datetime import datetime
from pathlib import Path
import json
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
from app import StudyApp, GLib, Gtk
from core import Schedule, State, ZONE
from test_density_plan import COMPLETIONS

OUT = ROOT.parent/'work/completion-audit-dec14'

def main():
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        schedule = Schedule(ROOT/'schedule.json')
        state = State(Path(folder)/'state.json', schedule)
        for key, at in COMPLETIONS.items(): state.mark(key, True, datetime.fromisoformat(at))
        for key in ('density-v3-P1a','density-v3-M5a'): state.mark(key,True,schedule.by_id[key].end)
        expected=set(state.completed)
        state.set_review('2026-12-11-I2', 'review', '')
        options = Namespace(preview_at='2026-12-14T19:25:00+04:00', state_dir=folder,
            background=False, floating=False, smoke_test=False, capture=None,
            preview_theme='dark', preview_view='focus', preview_width=1180,
            quit_after=5, floating_capture=None, floating_xid_file=None)
        app = StudyApp(options); errors=[]
        def check():
            try:
                window = app.window
                assert window.timer_label.get_text() == '40:00'
                assert window.subject_label.get_text() == 'الكيمياء'
                assert window.stat_values[2].get_text() == '٩ من ٨٦'
                baseline = window.analytics.total()
                event = app.schedule.at(app.now())
                assert event.pages == 'ص ٥٤-٦١'
                retired_rows = set(window.row_checks) & schedule.retired_work_ids
                assert retired_rows
                assert all(not window.row_checks[key].get_sensitive() for key in retired_rows)
                window.mark_current()
                assert window.analytics.total()['fraction'] > baseline['fraction']
                assert window.analytics.total()['done'] == baseline['done']+1
                app.state.mark(event.id, False, app.now()); window.update()
                assert window.analytics.total() == baseline
                assert window.analytics.streak(app.now())['current'] == 2
                app.preview_now=datetime(2026,12,15,8,10,tzinfo=ZONE)
                window.go_today();app.tick()
                assert app.schedule.at(app.now()).id=='density-v3-M5b'
                assert window.timer_label.get_text()=='40:00'
                window.mark_current()
                assert window.analytics.total()['fraction']>baseline['fraction']
                assert window.analytics.total()['done']==baseline['done']
                app.state.mark('density-v3-M5b',False,app.now());window.update()
                assert window.analytics.total()==baseline
                app.preview_now=datetime(2026,12,16,10,10,tzinfo=ZONE)
                window.go_today();app.tick()
                assert window.subject_label.get_text() == 'الكيمياء'
                assert window.timer_label.get_text() == '40:00'
                assert 'حصة' in window.plan_note.get_text()
                app.preview_now=datetime(2026,12,14,19,25,tzinfo=ZONE)
                window.go_today();app.tick()
                assert set(app.state.completed) == expected
                paintable=Gtk.WidgetPaintable.new(window)
                def capture():
                    try:
                        snapshot=Gtk.Snapshot.new()
                        paintable.snapshot(snapshot,window.get_width(),window.get_height())
                        node=snapshot.to_node();assert node is not None
                        renderer=window.get_native().get_renderer()
                        assert renderer.render_texture(node,None).save_to_png(str(OUT/'completion-interface.png'))
                    except Exception:traceback.print_exc();errors.append(True)
                    return False
                GLib.timeout_add(500,capture)
                report={'recovered_chemistry_and_geometry_slots':True,'retired_rows_disabled':True,
                    'partial_credit_and_undo':True,'original_progress_and_streak':True,
                    'wednesday_full_day':True,'temporary_state_only':True}
                (OUT/'gui-validation.json').write_text(json.dumps(report,indent=2))
                print('COMPLETION_GUI_OK', json.dumps(report), flush=True)
            except Exception:
                traceback.print_exc();errors.append(True)
            return False
        GLib.timeout_add(1000,check)
        code=app.run(['khutwa-completion-gui-test'])
        return 1 if code or errors else 0

if __name__=='__main__': raise SystemExit(main())
