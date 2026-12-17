#!/usr/bin/python3
"""Branded, pinned GTK3/Xwayland companion. The parent owns all study data."""
import argparse
import json
import logging
import os
from pathlib import Path
import signal
import sys
import time

os.environ["GDK_BACKEND"] = "x11"
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, Gio, GLib, Gtk, Pango
from branding import NAME, TAGLINE
from core import APP_ID
from floating_x11 import WindowPinState

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("khutwa-floating")


def text(value="", css="", center=False):
    widget = Gtk.Label(label=value, xalign=.5 if center else 0)
    widget.set_line_wrap(True)
    widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    widget.set_max_width_chars(35)
    for name in css.split():
        widget.get_style_context().add_class(name)
    return widget


def column(spacing=6):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


class FloatingWindow(Gtk.Window):
    def __init__(self, owner, object_path, capture=None, xid_file=None, start_pinned=True):
        super().__init__(title=NAME + " · المؤقت العائم")
        self.set_default_size(360, 440)
        self.set_resizable(False)
        self.set_skip_taskbar_hint(True)
        self.set_keep_above(start_pinned)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.get_style_context().add_class("khutwa-floating")
        self.set_icon_from_file(str(ROOT / "brand/assets/khutwa-icon-128.png"))
        self.connect("delete-event", self.on_close)
        self.connect("window-state-event", self.on_window_state)
        self.connect("map-event", self.on_map)
        self.connect("destroy", lambda *_: Gtk.main_quit())
        self.pin_state = WindowPinState()
        self.connect("destroy", lambda *_: self.pin_state.close())
        self.packet = None
        self.last_update = time.monotonic()
        self.desired_above = None
        self.refreshing = False
        self.capture_path = capture
        self.xid_file = xid_file
        self.owner = owner
        self.feedback_id = 0
        self.feedback_time = 0
        self.heartbeat = None
        self.closing = False

        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.actions = Gio.DBusActionGroup.get(self.connection, owner, object_path)
        self.actions.connect("action-state-changed", self.on_state)
        self.actions.connect("action-added", lambda *_: self.read_state())
        self.watch = Gio.bus_watch_name_on_connection(self.connection, owner, Gio.BusNameWatcherFlags.NONE,
                                                     lambda *_: None, lambda *_: self.destroy())

        header = Gtk.HeaderBar(show_close_button=False)
        header.get_style_context().add_class("floating-header")
        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        image = Gtk.Image.new_from_file(str(ROOT / "brand/assets/khutwa-icon-32.png"))
        brand.pack_start(image, False, False, 0)
        brand.pack_start(text(NAME, "float-brand"), False, False, 0)
        header.set_custom_title(brand)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
        close.set_tooltip_text("إخفاء النافذة العائمة")
        close.connect("clicked", lambda *_: self.on_close())
        header.pack_end(close)
        self.pin = Gtk.ToggleButton(label="تثبيت")
        self.pin.set_tooltip_text("تثبيت النافذة فوق النوافذ الأخرى")
        self.pin.connect("toggled", self.toggle_pin)
        header.pack_start(self.pin)
        self.set_titlebar(header)

        body = column(7)
        body.set_margin_top(14); body.set_margin_bottom(16)
        body.set_margin_start(19); body.set_margin_end(19)
        self.add(body)
        body.pack_start(text(TAGLINE, "float-tagline", True), False, False, 0)
        self.status = text("جارٍ ربط المؤقت…", "float-mode", True)
        self.subject = text("خُطوتك التالية", "float-subject", True)
        self.topic = text("", "float-topic", True)
        self.pages = text("", "float-pages", True)
        for widget in (self.status, self.subject, self.topic, self.pages):
            body.pack_start(widget, False, False, 0)
        self.timer = text("--:--", "float-timer", True)
        self.timer.set_direction(Gtk.TextDirection.LTR)
        self.timer.set_line_wrap(False)
        self.caption = text("", "float-caption", True)
        body.pack_start(self.timer, False, False, 0)
        body.pack_start(self.caption, False, False, 0)
        self.progress = Gtk.ProgressBar()
        body.pack_start(self.progress, False, False, 5)
        self.controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.controls.set_homogeneous(True)
        self.complete = Gtk.Button(label="تمت المراجعة")
        self.complete.get_style_context().add_class("float-primary")
        self.complete.connect("clicked", lambda *_: self.command("complete"))
        self.pause = Gtk.Button(label="إيقاف مؤقت")
        self.pause.connect("clicked", lambda *_: self.command("pause"))
        self.controls.pack_start(self.complete, True, True, 0)
        self.controls.pack_start(self.pause, True, True, 0)
        body.pack_start(self.controls, False, False, 0)
        self.next_label = text("", "float-next", True)
        body.pack_start(self.next_label, False, False, 5)
        self.streak_label = text("", "float-streak", True)
        body.pack_start(self.streak_label, False, False, 0)
        self.pin_status = text("", "float-footnote", True)
        body.pack_start(self.pin_status, False, False, 0)
        self.feedback = text("", "float-feedback", True)
        body.pack_start(self.feedback, False, False, 0)
        open_app = Gtk.Button(label="فتح خُطوة")
        open_app.get_style_context().add_class("float-secondary")
        open_app.connect("clicked", lambda *_: self.command("show"))
        body.pack_start(open_app, False, False, 2)
        self.show_all()
        self.complete.hide(); self.pause.hide(); self.feedback.hide()
        GLib.timeout_add(350, self.read_state)
        if capture:
            GLib.timeout_add(1600, self.capture)

    def on_map(self, *_):
        window = self.get_window()
        if self.xid_file:
            Path(self.xid_file).write_text(str(window.get_xid()))
        return False

    def on_state(self, _, name, value):
        if name == "floating-state":
            self.apply_packet(value)

    def read_state(self):
        value = self.actions.get_action_state("floating-state")
        if value:
            self.apply_packet(value)
        if self.get_window():
            self.update_pin(self.actual_above())
        if time.monotonic() - self.last_update > 4:
            self.timer.set_text("--:--")
            self.caption.set_text("بانتظار تحديث خُطوة…")
            self.complete.set_sensitive(False); self.pause.set_sensitive(False)
        return True

    def apply_packet(self, value):
        try:
            packet = json.loads(value.get_string())
            if packet.get("schema") != 1:
                return
        except (ValueError, TypeError):
            return
        if packet.get("heartbeat") == self.heartbeat:
            return
        self.heartbeat = packet.get("heartbeat")
        if not packet["enabled"]:
            self.destroy()
            return
        self.packet = packet
        self.last_update = time.monotonic()
        context = self.get_style_context()
        context.remove_class("light" if packet["dark"] else "dark")
        context.add_class("dark" if packet["dark"] else "light")
        self.status.set_text(packet["mode"] + (" · " + packet["range"] if packet["range"] else ""))
        self.subject.set_text(packet["subject"])
        self.topic.set_text(packet["topic"])
        self.pages.set_text(packet["pages"])
        self.pages.set_visible(bool(packet["pages"]))
        self.timer.set_text(packet["timer"])
        self.caption.set_text(packet["caption"])
        self.progress.set_fraction(packet["fraction"])
        self.complete.set_label(packet["complete_label"])
        self.complete.set_visible(packet["has_work"])
        self.complete.set_sensitive(packet["can_complete"])
        self.pause.set_visible(packet["manual"])
        self.pause.set_label(packet["pause_label"])
        self.pause.set_sensitive(packet["can_pause"])
        self.next_label.set_text(packet["next"])
        self.streak_label.set_text("ستريك " + packet["streak"] + " · " + packet["streak_label"])
        if self.desired_above != packet["above"]:
            self.desired_above = packet["above"]
            self.set_keep_above(self.desired_above)
        if self.get_window():
            self.update_pin(self.actual_above())
        feedback = packet.get("feedback", {})
        if feedback.get("id", 0) > self.feedback_id:
            self.feedback_id = feedback["id"]
            self.feedback_time = time.monotonic()
            self.feedback.set_text(feedback.get("message", ""))
            self.feedback.set_visible(bool(feedback.get("message")))
        elif time.monotonic() - self.feedback_time > 5:
            self.feedback.hide()

    def actual_above(self):
        return self.pin_state.read(self.get_window().get_xid()) if self.get_window() else None

    def update_pin(self, actual):
        if actual is None:
            self.pin_status.set_text("جارٍ التحقق من تثبيت النافذة…")
            return
        self.refreshing = True
        self.pin.set_active(actual)
        self.pin.set_label("مثبّت" if actual else "تثبيت")
        self.pin_status.set_text("مثبّتة فوق النوافذ الأخرى" if actual else "نافذة عادية · اضغط تثبيت لتبقى في الأعلى")
        self.refreshing = False

    def on_window_state(self, _, event):
        if event.changed_mask & Gdk.WindowState.ABOVE:
            self.update_pin(self.actual_above())
        return False

    def toggle_pin(self, widget):
        if not self.refreshing:
            desired = widget.get_active()
            self.set_keep_above(desired)
            self.command("pin-on" if desired else "pin-off")

    def command(self, action):
        token = self.packet["token"] if self.packet else ""
        self.actions.activate_action("floating-command", GLib.Variant("(ss)", (action, token)))

    def on_close(self, *_):
        if self.closing:
            return True
        self.closing = True
        self.command("close")
        self.connection.flush_sync(None)
        # Let the parent acknowledge close before our process exits, so its next
        # tick cannot mistake an ordinary close for a crashed companion.
        self.hide()
        GLib.timeout_add(1500, lambda: (self.destroy(), False)[1])
        return True

    def capture(self):
        import cairo
        width, height = self.get_allocated_width(), self.get_allocated_height()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        self.draw(cairo.Context(surface))
        surface.write_to_png(self.capture_path)
        print("FLOAT_CAPTURE_OK", self.capture_path, flush=True)
        return False


def main(window_factory=FloatingWindow):
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True)
    parser.add_argument("--object-path", required=True)
    parser.add_argument("--capture")
    parser.add_argument("--xid-file")
    parser.add_argument("--quit-after", type=float)
    parser.add_argument("--unpinned", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(NAME)
    Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL)
    ok, _ = Gtk.init_check([])
    if not ok or not isinstance(Gdk.Display.get_default(), GdkX11.X11Display):
        LOG.error("The pinned companion needs the available Xwayland display.")
        return 1
    provider = Gtk.CssProvider()
    provider.load_from_path(str(ROOT / "floating.css"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window = window_factory(args.owner, args.object_path, args.capture, args.xid_file, not args.unpinned)
    if args.quit_after:
        GLib.timeout_add(int(args.quit_after * 1000), lambda: (window.destroy(), False)[1])
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
