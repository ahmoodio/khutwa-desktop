"""Two real windows, a moving clock, repainting, recovery, and identical frames."""
from argparse import Namespace
from datetime import datetime, timedelta
from pathlib import Path
import hashlib
import json
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import StudyApp, GLib, Gtk
from core import ZONE

OUT = ROOT.parent / "work/timer-sync-checks"


class MovingApp(StudyApp):
    def __init__(self, options):
        self.base = datetime(2026, 12, 11, 14, 4, 57, tzinfo=ZONE)
        self.epoch = time.monotonic()
        self.hold_publication = False
        self.frames = {}
        self.paints = 0
        super().__init__(options)

    def now(self):
        return self.base + timedelta(seconds=time.monotonic() - self.epoch)

    def do_activate(self):
        super().do_activate()
        # Keep the paintable alive across frames. A newly-created paintable can
        # have no render node until GTK paints it on the next frame.
        self.test_paintable = Gtk.WidgetPaintable.new(self.window)

    def jump(self, value):
        self.base, self.epoch = value, time.monotonic()
        self.tick()

    def publish_floating(self, timer_view=None):
        if self.hold_publication:
            return
        super().publish_floating(timer_view)
        if self.window:
            packet = json.loads(self.floating_state_action.get_state().get_string())
            actual = self.window.timer_label.get_text()
            assert actual == packet["timer"], (actual, packet["timer"])
            self.frames[packet["heartbeat"]] = {"timer": actual, "kind": packet["kind"]}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as folder:
        options = Namespace(preview_at="2026-12-11T14:04:57+04:00", state_dir=folder,
                            background=False, floating=True, smoke_test=False, capture=None,
                            preview_theme="dark", preview_view="focus", preview_width=1080,
                            quit_after=23, floating_capture=None, floating_xid_file=None,
                            floating_sync_test_client=True)
        app = MovingApp(options)
        checks = []
        failures = []
        hashes = []
        paused_timer = []

        def later(ms, function):
            def wrapped():
                try:
                    function()
                except Exception:
                    traceback.print_exc()
                    failures.append(function.__name__)
                    app.quit_safely()
                return False
            GLib.timeout_add(ms, wrapped)

        def capture(name):
            path = OUT / (name + ".png")
            path.unlink(missing_ok=True)
            snapshot = Gtk.Snapshot.new()
            app.test_paintable.snapshot(snapshot, app.window.get_width(), app.window.get_height())
            node = snapshot.to_node()
            assert node is not None, "The test window has not painted yet"
            renderer = app.window.get_native().get_renderer()
            assert renderer.render_texture(node, None).save_to_png(str(path))
            assert path.is_file()
            hashes.append(hashlib.sha256(path.read_bytes()).hexdigest())

        def check_renderer():
            assert app.window.get_native().get_renderer().__gtype__.name == "GskCairoRenderer"
            def painted(*_):
                app.paints += 1
            app.window.get_frame_clock().connect("after-paint", painted)
            assert app.current_timer_view()["kind"] == "study"
            capture("frame-a")
            checks.append("cairo_renderer")

        def check_repaint():
            capture("frame-b")
            assert hashes[0] != hashes[1]
            checks.append("countdown_repainted")

        def hide_after_boundary():
            assert app.current_timer_view()["kind"] == "break"
            app.window.set_visible(False)
            checks.append("automatic_session_boundary")

        def restore():
            app.show_window()
            assert app.window.timer_label.get_text() == json.loads(app.floating_state_action.get_state().get_string())["timer"]
            checks.append("hidden_window_restored_current_time")

        def jump_forward():
            app.jump(datetime(2026, 12, 11, 18, 13, tzinfo=ZONE))
            assert app.window.subject_label.get_text() == "التربية الإسلامية"
            checks.append("clock_jump_recovered")

        def manual():
            app.window.begin_manual(app.schedule.by_id["2026-12-11-M1"])
            assert app.current_timer_view()["kind"] == "manual"

        def pause():
            app.window.pause_manual()
            paused_timer.append(app.window.timer_label.get_text())

        def resume():
            assert app.window.timer_label.get_text() == paused_timer[0]
            app.window.pause_manual()
            checks.append("pause_preserved_remaining")

        def stop_feed():
            assert app.window.timer_label.get_text() != paused_timer[0]
            app.window.return_to_schedule()
            app.hold_publication = True
            checks.append("resume_continues_countdown")

        def recover_feed():
            rows = json.loads((Path(folder) / "helper-report.json").read_text())
            stale = [item for item in rows if item["stale"]]
            assert stale and all(item["timer"] == "--:--" and not item["complete_enabled"] for item in stale)
            app.hold_publication = False
            app.tick()
            checks.append("stale_timer_not_shown_as_live")

        def finish():
            rows = json.loads((Path(folder) / "helper-report.json").read_text())
            matched = [row for row in rows if not row["stale"] and row["heartbeat"] in app.frames]
            assert len(matched) >= 10
            mismatches = [(row["timer"], app.frames[row["heartbeat"]]["timer"]) for row in matched
                          if row["timer"] != app.frames[row["heartbeat"]]["timer"]]
            assert not mismatches, mismatches
            assert {"study", "break", "manual"} <= {row["kind"] for row in matched}
            assert not rows[-1]["stale"] and rows[-1]["timer"] != "--:--"
            assert app.paints >= 10
            assert not app.state.completed and not app.state.activity and not app.state.reviews and app.state.manual is None
            capture("recovered-main")
            checks.append("both_widgets_match_shared_frames")
            report = {"renderer": "GskCairoRenderer", "matched_frames": len(matched), "painted_frames": app.paints,
                      "checks": checks, "study_data_unchanged": True}
            (OUT / "sync-validation.json").write_text(json.dumps(report, indent=2))
            print("TIMER_SYNC_GUI_OK", json.dumps(report), flush=True)
            app.quit_safely()

        for delay, callback in ((1500, check_renderer), (2600, check_repaint), (4500, hide_after_boundary),
                                (6000, restore), (7000, jump_forward), (8000, manual), (9000, pause),
                                (10500, resume), (12500, stop_feed), (17300, recover_feed), (19500, finish)):
            later(delay, callback)
        assert app.run(["khutwa-timer-sync-gui-test"]) == 0
        assert not failures and "both_widgets_match_shared_frames" in checks


if __name__ == "__main__":
    main()
