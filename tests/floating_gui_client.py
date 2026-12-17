"""Exercises real controls and compositor stacking in an isolated test session."""
from pathlib import Path
import json
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from floating_window import FloatingWindow, Gdk, GLib, Gtk, main


class TestFloating(FloatingWindow):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        GLib.timeout_add(2200, self.cover)

    def cover(self):
        assert self.packet["timer"] == "35:00"
        assert self.actual_above()
        self.cover_window = Gtk.Window(title="Khutwa stacking verification")
        self.cover_window.set_default_size(500, 500)
        self.cover_window.add(Gtk.Label(label="اختبار بقاء خُطوة فوق نافذة أخرى"))
        self.cover_window.show_all()
        self.cover_window.present()
        GLib.timeout_add(450, self.check_stack)
        return False

    def check_stack(self):
        result = subprocess.run(["xprop", "-root", "_NET_CLIENT_LIST_STACKING"], capture_output=True, text=True, check=True)
        ids = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", result.stdout)]
        assert ids.index(self.get_window().get_xid()) > ids.index(self.cover_window.get_window().get_xid()), result.stdout
        self.cover_window.destroy()
        self.pin.set_active(False)
        GLib.timeout_add(450, self.check_unpinned)
        return False

    def check_unpinned(self):
        native = subprocess.check_output(["xprop", "-id", str(self.get_window().get_xid()), "_NET_WM_STATE"], text=True)
        assert "_NET_WM_STATE_ABOVE" not in native
        assert self.actual_above() is False
        assert not self.pin.get_active()
        assert not self.packet["above"]
        self.pin.set_active(True)
        GLib.timeout_add(450, self.check_pinned)
        return False

    def check_pinned(self):
        assert self.actual_above()
        assert self.packet["above"]
        self.complete.clicked()
        GLib.timeout_add(450, self.check_completed)
        return False

    def check_completed(self):
        assert self.packet["streak"] == "1"
        assert not self.packet["can_complete"]
        assert not self.complete.get_sensitive()
        self.command("show")
        GLib.timeout_add(450, self.finish)
        return False

    def finish(self):
        assert self.actual_above()
        report = ROOT.parent / "work/floating-checks/client-report.json"
        report.write_text(json.dumps({"stack_above_other_window": True, "unpin_and_pin": True,
                                      "complete_through_actual_button": True,
                                      "streak_synced": True, "stays_above_after_opening_main": True}, indent=2))
        print("FLOAT_UI_OK: real stacking, pin/unpin controls, completion button, streak sync, main window focus", flush=True)
        self.on_close()
        return False


if __name__ == "__main__":
    raise SystemExit(main(window_factory=TestFloating))
