"""Native UI check for subject grouping, new partial credit, and the unchanged live task."""
from argparse import Namespace
from datetime import datetime,date
from pathlib import Path
import json,sys,tempfile,traceback
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from app import StudyApp,GLib,Gtk
from core import Schedule,State,ZONE
from test_density_plan import COMPLETIONS
OUT=ROOT.parent/'work/focused-plan-dec14'

def main():
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        schedule=Schedule(ROOT/'schedule.json');state=State(Path(folder)/'state.json',schedule)
        for key,at in COMPLETIONS.items():state.mark(key,True,datetime.fromisoformat(at))
        for key in ('density-v3-P1a','density-v3-M5a'):state.mark(key,True,schedule.by_id[key].end)
        state.set_review('2026-12-11-I2','review','')
        expected=set(state.completed)
        options=Namespace(preview_at='2026-12-14T19:25:00+04:00',state_dir=folder,
            background=False,floating=False,smoke_test=False,capture=None,preview_theme='dark',
            preview_view='focus',preview_width=1180,quit_after=5,floating_capture=None,floating_xid_file=None)
        app=StudyApp(options);errors=[]
        def check():
            try:
                window=app.window
                assert window.subject_label.get_text()=='الكيمياء'
                assert window.timer_label.get_text()=='40:00'
                next_task=schedule.next(app.now(),work_only=True)
                assert next_task.subject=='P' and next_task.start.hour==20 and next_task.start.minute==10
                baseline=window.analytics.total()
                app.preview_now=datetime(2026,12,15,14,25,tzinfo=ZONE)
                window.go_today();app.tick()
                tasks=[e for e in schedule.on(date(2026,12,15)) if e.kind=='study' and e.id not in schedule.retired_work_ids]
                assert {e.subject for e in tasks}=={'C','M'}
                assert window.subject_label.get_text()=='الرياضيات المتقدمة'
                assert window.timer_label.get_text()=='30:00'
                event=schedule.at(app.now())
                assert event.id.startswith('focus-v5-') and '٩٩-١٠٣' in event.pages
                window.mark_current()
                assert window.analytics.total()['fraction']>baseline['fraction']
                assert window.analytics.total()['done']==baseline['done']
                app.state.mark(event.id,False,app.now());window.update()
                assert window.analytics.total()==baseline
                assert set(app.state.completed)==expected
                assert app.lookup_action('pdf') and app.lookup_action('pdf-daily')
                paintable=Gtk.WidgetPaintable.new(window)
                def capture():
                    try:
                        snap=Gtk.Snapshot.new();paintable.snapshot(snap,window.get_width(),window.get_height())
                        node=snap.to_node();assert node is not None
                        renderer=window.get_native().get_renderer()
                        assert renderer.render_texture(node,None).save_to_png(str(OUT/'focused-interface.png'))
                    except Exception:traceback.print_exc();errors.append(True)
                    return False
                GLib.timeout_add(500,capture)
                report={'live_task_unchanged':True,'two_subject_day':True,'new_pages_and_timer':True,
                        'partial_credit_undo_exact':True,'all_13_completions_unchanged':True,'temporary_state_only':True}
                (OUT/'gui-validation.json').write_text(json.dumps(report,indent=2))
                print('FOCUSED_GUI_OK',json.dumps(report),flush=True)
            except Exception:traceback.print_exc();errors.append(True)
            return False
        GLib.timeout_add(1000,check)
        result=app.run(['khutwa-focused-gui-test'])
        return 1 if result or errors else 0
if __name__=='__main__':raise SystemExit(main())
