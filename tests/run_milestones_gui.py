"""Real GTK controls with an isolated four-session history, never user data."""
from argparse import Namespace
from pathlib import Path
import json
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import StudyApp, GLib, Gtk, Gdk
from core import Schedule, State
from progress import BADGES
from test_milestones import when


def main():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "state.json"
        schedule = Schedule(ROOT / "schedule.json")
        state = State(path, schedule)
        tasks = [e for e in schedule.events if e.kind == "study"]
        for event in tasks[:4]:
            state.mark(event.id, True, when())
        original = json.loads(path.read_text())
        options = Namespace(preview_at=when().isoformat(), state_dir=folder,
                            background=False, floating=False, smoke_test=False, capture=None,
                            preview_theme="dark", preview_view="milestones", preview_width=1080,
                            quit_after=6, floating_capture=None, floating_xid_file=None)
        app = StudyApp(options)
        passed = []

        def check():
            try:
                panel = app.window.progress_page.milestones
                assert len(panel.states) == 24 and len(panel.rendered_keys) == 6
                assert "خمس خطوات" in panel.next_title.get_text()
                assert panel.next_bar.get_fraction() == .8
                icons = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
                assert all(icons.has_icon(b.icon) for b in BADGES)
                panel.expand.emit("clicked")
                assert len(panel.rendered_keys) == 24
                panel.group_filter.set_selected(4)
                assert len(panel.rendered_keys) == 5
                panel.status_filter.set_selected(2)
                assert not panel.rendered_keys and panel.empty.get_visible()
                panel.group_filter.set_selected(0)
                assert panel.rendered_keys == ["first"]
                assert json.loads(path.read_text()) == original
                panel.group_filter.set_selected(4)
                app.window.show_event(tasks[0])
                dialog = app.window.get_visible_dialog()
                dialog.note_view.get_buffer().set_text("أتثبت من إشارة الجذر")
                dialog.rating_dropdown.set_selected(3)
                dialog.save_review_button.emit("clicked")
                assert panel.rendered_keys == ["first_note"]
                assert panel.group_filter.get_selected() == 4 and panel.status_filter.get_selected() == 2
                restored = State(path, schedule)
                assert restored.completed == set(original["completed"])
                assert restored.reviews[tasks[0].id]["note"] == "أتثبت من إشارة الجذر"
                assert restored.reviews[tasks[0].id]["confidence"] == "difficult"
                passed.append(True)
                print("MILESTONES_GUI_OK: 24 cards, nearest goal, expand, category/status filters, empty state, note action, old progress preserved", flush=True)
            except Exception:
                traceback.print_exc()
            finally:
                app.quit_safely()
            return False

        GLib.timeout_add(1800, check)
        assert app.run(["khutwa-milestones-gui-test"]) == 0
        assert passed, "The milestone controls did not pass."


if __name__ == "__main__":
    main()
