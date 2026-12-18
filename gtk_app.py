#!/usr/bin/python3
"""Arabic, local-only GNOME study timer for the verified December 2026 plan."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
import logging
import os
from pathlib import Path
import subprocess
import sys

# The Intel Vulkan renderer lost its device on this desktop and left the main
# window frozen while the timer kept running. Use GTK's Cairo fallback locally.
# This must run before GTK initializes; it does not change desktop settings.
os.environ.setdefault("GSK_RENDERER", "cairo")

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from core import (APP_ID, ZONE, Alerts, ManualTimer, Schedule, State,
                  ar, clock_text, date_text, duration_text)
from progress import Progress, BADGES
from dashboard import StreakPanel, ProgressPage
from branding import IDENTITY, NAME, NAME_EN, TAGLINE, VERSION
from floating_model import snapshot as timer_snapshot, session_command
from floating_manager import FloatingManager
from agenda_filter import matches
from study_plan import WeakReviewPlanner, subject_badges, exam_countdown
from resources_page import ResourcesPage
from portable_data import prepare_data_dir
from plan_store import PlanStore
from plan_editor import PlanEditor

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("study-timer")


def label(text="", css=None, *, wrap=True, xalign=0):
    widget = Gtk.Label(label=text, xalign=xalign)
    widget.set_wrap(wrap)
    widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if css:
        for name in css.split():
            widget.add_css_class(name)
    return widget


def box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css=None):
    widget = Gtk.Box(orientation=orientation, spacing=spacing)
    if css:
        widget.add_css_class(css)
    return widget


def button(text, callback, css=None, icon=None):
    widget = Gtk.Button(label=text) if not icon else Gtk.Button(icon_name=icon)
    if icon:
        widget.set_tooltip_text(text)
    if css:
        for name in css.split():
            widget.add_css_class(name)
    widget.connect("clicked", callback)
    return widget


def margins(widget, value):
    for side in ("top", "bottom", "start", "end"):
        getattr(widget, "set_margin_" + side)(value)


def autostart_path():
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "autostart" / (APP_ID + ".desktop")


def set_autostart(enabled):
    target = autostart_path()
    if not enabled:
        target.unlink(missing_ok=True)
        return
    # Quote according to the desktop-entry Exec rules (not shell syntax).
    executable = str(ROOT / "gtk_app.py").replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$").replace("%", "%%")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f'[Desktop Entry]\nType=Application\nName={NAME}\nName[en]={NAME_EN}\nExec=/usr/bin/python3 "{executable}" --background\nIcon={APP_ID}\nTerminal=false\nX-GNOME-Autostart-enabled=true\n', encoding="utf-8")


class StudyWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=NAME + " — " + TAGLINE, default_width=1080, default_height=900)
        self.app = app
        self.schedule, self.state = app.schedule, app.state
        self.add_css_class("study-app")
        manager = Adw.StyleManager.get_default()
        def sync_theme(*_):
            self.remove_css_class("light" if manager.get_dark() else "dark")
            self.add_css_class("dark" if manager.get_dark() else "light")
        self.theme_handler=manager.connect("notify::dark", sync_theme)
        sync_theme()
        self.connect("close-request", self.on_close)
        self.connect("map", self.on_mapped)
        self.rows = {}
        self.row_checks = {}
        self.row_status = {}
        self.row_weak = {}
        self.last_key = None
        self.display_day = self.clamp_day(app.now().date())
        self.last_today = app.now().date()
        self.analytics = Progress(self.schedule, self.state)
        self.last_progress_key = None
        self.set_size_request(560, 520)

        outer = box(spacing=0)
        header = Adw.HeaderBar()
        header.add_css_class("brand-header")
        self.views = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=180, vexpand=True)
        self.views.add_css_class("app-body")
        switcher = Gtk.StackSwitcher(stack=self.views)
        switcher.add_css_class("view-switcher")
        header.set_title_widget(switcher)
        menu = Gio.Menu()
        for title, action in (("الإعدادات والتنبيهات", "app.preferences"),
                              ("تعديل الخطة وتوليد الجدول · Gemini", "app.edit-plan"),
                              ("النافذة العائمة", "app.floating"),
                              ("محطات الإنجاز", "app.milestones"),
                              ("زاويتي ونماذج الامتحانات", "app.resources"),
                              ("الجدول والتعديلات PDF", "app.pdf"),
                              ("أوراق المذاكرة اليومية PDF", "app.pdf-daily"),
                              ("عن خُطوة وهويته", "app.about"),
                              ("طريقة الاستخدام", "app.help"),
                              ("إنهاء التطبيق والتنبيهات", "app.quit")):
            menu.append(title, action)
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        self.menu_button = menu_button
        menu_button.set_tooltip_text("القائمة")
        header.pack_end(menu_button)
        floating_button = Gtk.ToggleButton(icon_name="window-new-symbolic", action_name="app.floating")
        floating_button.set_tooltip_text("إظهار المؤقت العائم فوق النوافذ")
        header.pack_end(floating_button)
        header.pack_start(button("اليوم", lambda *_: self.go_today(), "flat", "go-home-symbolic"))
        brand = box(Gtk.Orientation.HORIZONTAL, 7)
        brand_image = Gtk.Image.new_from_file(str(ROOT / "assets" / (APP_ID + ".svg")))
        brand_image.set_pixel_size(30)
        brand.append(brand_image)
        brand_name = label(NAME, "brand-name", wrap=False)
        brand.append(brand_name)
        header.pack_start(brand)
        outer.append(header)

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.scroller = scroll
        scroll.add_css_class("app-scroll")
        clamp = Adw.Clamp(maximum_size=1120, tightening_threshold=850)
        page = box(spacing=14, css="page")
        title_row = box(Gtk.Orientation.HORIZONTAL, 8)
        headings = box(spacing=2)
        headings.set_hexpand(True)
        headings.append(label(TAGLINE, "brand"))
        self.date_label = label("", "subtitle")
        headings.append(self.date_label)
        title_row.append(headings)
        self.clock_label = label("", "subtitle", wrap=False)
        self.clock_label.set_direction(Gtk.TextDirection.LTR)
        title_row.append(self.clock_label)
        page.append(title_row)
        self.plan_note = label("", "footer-note")
        page.append(self.plan_note)

        self.hero = box(spacing=6, css="hero")
        self.hero.set_hexpand(True)
        top = box(Gtk.Orientation.HORIZONTAL, 10)
        self.mode_label = label("متابعة تلقائية للجدول", "mode")
        self.mode_label.set_hexpand(True)
        top.append(self.mode_label)
        self.range_label = label("", "timer-caption", wrap=False)
        top.append(self.range_label)
        self.hero.append(top)
        self.subject_label = label("", "subject")
        self.hero.append(self.subject_label)
        self.topic_label = label("", "topic")
        self.hero.append(self.topic_label)
        self.pages_label = label("", "pages")
        self.hero.append(self.pages_label)
        self.target_label = label("", "target")
        self.hero.append(self.target_label)
        self.timer_label = label("00:00", "timer", wrap=False, xalign=.5)
        self.timer_label.set_direction(Gtk.TextDirection.LTR)
        self.hero.append(self.timer_label)
        self.timer_caption = label("", "timer-caption", xalign=.5)
        self.hero.append(self.timer_caption)
        self.progress = Gtk.ProgressBar()
        self.progress.set_margin_top(8)
        self.hero.append(self.progress)
        controls = box(spacing=8)
        controls.set_halign(Gtk.Align.CENTER)
        controls.set_margin_top(10)
        self.done_button = button("تمت المراجعة", self.mark_current, "primary")
        self.pause_button = button("إيقاف مؤقت", self.pause_manual)
        self.return_button = button("العودة إلى الجدول", self.return_to_schedule)
        self.restart_button = button("ابدأ جلسة تعويض", self.start_current)
        controls.append(self.done_button)
        secondary_controls = box(Gtk.Orientation.HORIZONTAL, 8)
        secondary_controls.set_halign(Gtk.Align.CENTER)
        for control in (self.pause_button, self.return_button, self.restart_button):
            secondary_controls.append(control)
        controls.append(secondary_controls)
        self.hero.append(controls)
        focus_row = box(Gtk.Orientation.HORIZONTAL, 16)
        focus_row.append(self.hero)
        self.streak_panel = StreakPanel(self)
        focus_row.append(self.streak_panel)
        page.append(focus_row)

        self.next_box = box(spacing=2, css="next-box")
        self.next_box.append(label("التالي في الجدول", "next-title"))
        self.next_label = label("", "next-value")
        self.next_box.append(self.next_label)
        page.append(self.next_box)

        self.exam_expander = Gtk.Expander(label="الامتحانات القادمة")
        exam_grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                min_children_per_line=1, max_children_per_line=2,
                                row_spacing=8, column_spacing=8)
        self.exam_cards = {}
        for exam in self.schedule.events:
            if exam.kind != "exam":
                continue
            card = box(spacing=5, css="surface-card")
            card.append(label(self.schedule.name(exam), "card-heading"))
            card.append(label(subject_badges(self.schedule, exam.subject), "subject-tag"))
            card.append(label(date_text(exam.start.date()) + " · " + clock_text(exam.start) + "–" + clock_text(exam.end), "small"))
            countdown = label("", "exam-countdown")
            card.append(countdown)
            exam_grid.insert(card,-1)
            self.exam_cards[exam.id] = (exam,card,countdown)
        self.exam_expander.set_child(exam_grid)
        page.append(self.exam_expander)

        stats = box(Gtk.Orientation.HORIZONTAL, 8)
        self.stat_values = []
        for title in ("جلسات اليوم المحدد", "المتبقي من مهام اليوم", "المكتمل من الخطة الحالية"):
            tile = box(spacing=3, css="stat")
            tile.set_hexpand(True)
            value = label("", "stat-value", xalign=.5)
            tile.append(value)
            tile.append(label(title, "stat-label", xalign=.5))
            stats.append(tile)
            self.stat_values.append(value)
        page.append(stats)
        self.daily_progress = Gtk.ProgressBar(show_text=False)
        self.daily_progress.add_css_class("daily-progress")
        page.append(self.daily_progress)

        nav = box(Gtk.Orientation.HORIZONTAL, 8)
        nav.set_margin_top(6)
        agenda_title = label("جلساتك ومواعيدك", "section-title")
        agenda_title.set_hexpand(True)
        nav.append(agenda_title)
        days = [self.schedule.start_date + timedelta(days=i) for i in range((self.schedule.end_date-self.schedule.start_date).days+1)]
        self.days = days
        self.day_picker = Gtk.DropDown.new_from_strings([date_text(d) for d in days])
        self.day_picker.set_tooltip_text("اختر يومًا لعرض جلساته")
        self.day_picker.set_selected(days.index(self.display_day))
        self.day_picker.connect("notify::selected", self.change_day)
        self.previous_day = button("اليوم السابق", lambda *_: self.move_day(-1), "flat", "go-next-symbolic")
        self.next_day = button("اليوم التالي", lambda *_: self.move_day(1), "flat", "go-previous-symbolic")
        nav.append(self.previous_day)
        nav.append(self.day_picker)
        nav.append(self.next_day)
        page.append(nav)
        filters = box(spacing=10, css="agenda-tools")
        self.agenda_search = Gtk.SearchEntry(placeholder_text="ابحث عن مادة، درس أو صفحة…", hexpand=True)
        self.agenda_search.set_tooltip_text("البحث في جلسات اليوم المحدد · Ctrl+F")
        self.agenda_search.connect("search-changed", lambda *_: self.filter_rows())
        filters.append(self.agenda_search)
        filter_row = box(Gtk.Orientation.HORIZONTAL, 8)
        self.subject_keys = [None] + [key for key,value in self.schedule.subjects.items()
                                     if key != "R" and not value.get("archived")]
        self.subject_filter = Gtk.DropDown.new_from_strings(
            ["كل المواد"] + [self.schedule.subjects[key]["name"] for key in self.subject_keys[1:]])
        self.subject_filter.set_hexpand(True)
        self.subject_filter.set_tooltip_text("تصفية حسب المادة")
        self.subject_filter.connect("notify::selected", lambda *_: self.filter_rows())
        self.status_filter = Gtk.DropDown.new_from_strings(["كل الجلسات", "غير المنجز", "المنجز"])
        self.status_filter.set_tooltip_text("تصفية حسب الإنجاز")
        self.status_filter.connect("notify::selected", lambda *_: self.filter_rows())
        filter_row.append(self.subject_filter)
        filter_row.append(self.status_filter)
        filter_row.append(button("مسح الفلاتر", lambda *_: self.clear_filters(), "flat", "edit-clear-all-symbolic"))
        filters.append(filter_row)
        self.agenda_result = label("", "muted small")
        filters.append(self.agenda_result)
        page.append(filters)
        self.agenda = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.agenda.add_css_class("agenda")
        self.agenda.connect("row-activated", lambda _, row: self.show_event(row.event))
        page.append(self.agenda)
        self.agenda_empty = box(spacing=6, css="surface-card")
        self.agenda_empty.append(label("لا توجد جلسات مطابقة", "card-heading", xalign=.5))
        self.agenda_empty.append(label("جرّب كلمة أخرى أو امسح الفلاتر لعرض جلسات اليوم.", "muted", xalign=.5))
        self.agenda_empty.append(button("عرض كل الجلسات", lambda *_: self.clear_filters()))
        self.agenda_empty.set_visible(False)
        page.append(self.agenda_empty)
        self.hide_breaks = Gtk.CheckButton(label="عرض جلسات المذاكرة والامتحانات فقط")
        self.hide_breaks.set_active(True)
        self.hide_breaks.connect("toggled", lambda *_: self.filter_rows())
        page.append(self.hide_breaks)
        self.group_subjects = Gtk.CheckButton(label="تجميع قائمة المهام حسب المادة", active=True)
        self.group_subjects.connect("toggled", lambda *_: self.rebuild_agenda())
        page.append(self.group_subjects)
        self.weak_queue_label = label("", "footer-note")
        page.append(self.weak_queue_label)
        self.exam_label = label("", "subtitle")
        self.exam_label.set_margin_top(4)
        page.append(self.exam_label)
        page.append(label("اختر أي جلسة لعرض هدفها أو تعويضها. المواعيد بتوقيت عُمان؛ يُراعى أذان المسجد وإقامته.", "footer-note"))
        self.background_note = label("إغلاق النافذة يُبقي التنبيهات فعّالة. للإيقاف الكامل اختر «إنهاء التطبيق» من القائمة.", "footer-note")
        page.append(self.background_note)
        clamp.set_child(page)
        scroll.set_child(clamp)
        self.views.add_titled(scroll, "focus", "التركيز")
        self.progress_page = ProgressPage(self)
        self.views.add_titled(self.progress_page, "progress", "إنجازي")
        self.resources_page = ResourcesPage(self,getattr(app,'reusable_browser',None))
        self.views.add_titled(self.resources_page, "resources", "زاويتي")
        self.views.connect("notify::visible-child-name", lambda stack,_:
                           self.resources_page.ensure_loaded() if stack.get_visible_child_name()=="resources" else None)
        outer.append(self.views)
        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(outer)
        self.set_content(self.toasts)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 850px"))
        narrow.add_setter(focus_row, "orientation", Gtk.Orientation.VERTICAL)
        narrow.add_setter(self.streak_panel, "width-request", -1)
        narrow.add_setter(brand_name, "visible", False)
        self.add_breakpoint(narrow)
        self.rebuild_agenda()
        self.update()
        # Keep startup focus outside the scroll area, including during breaks
        # when the hero's work buttons are hidden.
        self.set_focus(menu_button)
        if self.state.warning:
            self.toast(self.state.warning)

    def clamp_day(self, day):
        return max(self.schedule.start_date, min(self.schedule.end_date, day))

    def toast(self, message):
        self.toasts.add_toast(Adw.Toast.new(message))

    def on_close(self, *_):
        if self.state.data["background"]:
            self.set_visible(False)
            self.app.notify("background", "خُطوة يتابع جدولك في الخلفية", "ستصلك تنبيهات الجدول. افتح خُطوة للعودة إلى المؤقت.", sound=False)
            return True
        self.app.quit_safely()
        return False

    def go_today(self):
        self.views.set_visible_child_name("focus")
        self.day_picker.set_selected(self.days.index(self.clamp_day(self.app.now().date())))

    def change_day(self, *_):
        self.display_day = self.days[self.day_picker.get_selected()]
        self.rebuild_agenda()
        self.update()

    def move_day(self, offset):
        self.day_picker.set_selected(max(0, min(len(self.days) - 1,
                                              self.day_picker.get_selected() + offset)))

    def clear_filters(self):
        self.agenda_search.set_text("")
        self.subject_filter.set_selected(0)
        self.status_filter.set_selected(0)
        self.hide_breaks.set_active(False)
        self.filter_rows()

    def search_agenda(self):
        self.views.set_visible_child_name("focus")
        self.agenda_search.grab_focus()

    def rebuild_agenda(self):
        child = self.agenda.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.agenda.remove(child)
            child = nxt
        self.rows, self.row_checks, self.row_status, self.row_weak = {}, {}, {}, {}
        note = self.schedule.data.get("day_notes", {}).get(self.display_day.isoformat(), "")
        self.plan_note.set_text(note or self.schedule.data.get("plan_notice", ""))
        self.plan_note.set_visible(bool(self.plan_note.get_text()))
        daily_events = self.schedule.on(self.display_day)
        if hasattr(self, "group_subjects") and self.group_subjects.get_active():
            deadlines = {e.subject:e.start for e in self.schedule.events if e.kind == "exam"}
            daily_events = sorted(daily_events, key=lambda e:(
                0 if e.kind == "exam" else 1 if e.kind == "study" else 2 if e.kind == "reserve" else 3,
                deadlines.get(e.subject, e.start.replace(year=2099)), e.subject or "", e.start))
        for event in daily_events:
            row = Gtk.ListBoxRow()
            row.event = event
            row.set_activatable(True)
            content = box(Gtk.Orientation.HORIZONTAL, 12)
            margins(content, 8 if event.kind != "break" else 5)
            timing = label(clock_text(event.start) + "\n" + clock_text(event.end), "time", wrap=False, xalign=.5)
            timing.set_width_chars(5)
            timing.set_direction(Gtk.TextDirection.LTR)
            content.append(timing)
            description = box(spacing=2)
            description.set_hexpand(True)
            name = self.schedule.name(event)
            grouped = hasattr(self, "group_subjects") and self.group_subjects.get_active() and event.kind == "study"
            if grouped:
                name = event.title
            if event.review_only:
                name += " · تثبيت إضافي"
            description.append(label(name, "break-label" if event.kind == "break" else "row-title"))
            if event.is_work:
                detail = label(event.pages if grouped else event.title + " · " + event.pages, "row-detail")
                detail.set_lines(2)
                detail.set_ellipsize(Pango.EllipsizeMode.END)
                detail.set_tooltip_text(event.pages)
                description.append(detail)
                description.append(label(duration_text(event.minutes), "task-minutes"))
            elif event.kind == "exam":
                description.append(label("موعد الامتحان صباحًا", "row-detail"))
                row.add_css_class("exam")
            content.append(description)
            status = label("", "row-detail", wrap=False)
            content.append(status)
            self.row_status[event.id] = status
            if event.kind == "study":
                weak = Gtk.ToggleButton(icon_name="view-refresh-symbolic")
                weak.add_css_class("flat")
                writing = self.schedule.subjects[event.subject].get("study_mode") == "writing_only"
                weak.set_tooltip_text("يحتاج تدريب كتابة · اضغط ثانية لإلغاء الطلب" if writing else "ضعيف / يحتاج إعادة قراءة الكتاب · اضغط ثانية لإلغاء الطلب")
                weak.set_active(self.state.review_for(event.id).get("confidence") in {"review", "difficult"})
                weak.connect("toggled", self.toggle_weak, event)
                content.append(weak)
                self.row_weak[event.id] = weak
            if event.is_work:
                check = Gtk.CheckButton()
                check.set_tooltip_text("تمت مراجعة هذه الجلسة")
                check.set_active(event.id in self.state.completed)
                if event.id in self.schedule.retired_work_ids and event.id not in self.state.completed:
                    check.set_sensitive(False)
                    check.set_tooltip_text("أعيد توزيع هذه المهمة؛ سجّل إنجاز الأجزاء في الجدول الجديد.")
                check.connect("toggled", self.toggle_complete, event)
                content.append(check)
                self.row_checks[event.id] = check
            row.set_child(content)
            self.agenda.append(row)
            self.rows[event.id] = row
        if not self.rows:
            row = Gtk.ListBoxRow(activatable=False, selectable=False)
            empty = label(note or "لا توجد جلسات مجدولة لهذا اليوم.", "footer-note")
            margins(empty, 16)
            row.set_child(empty)
            self.agenda.append(row)
        if hasattr(self, "hide_breaks"):
            self.filter_rows()

    def toggle_weak(self, control, event):
        review = self.state.review_for(event.id)
        current = review.get("confidence") in {"review", "difficult"}
        if current == control.get_active():
            return
        self.state.set_review(event.id, "difficult" if control.get_active() else "secure", review.get("note", ""))
        self.app.refresh_weak_plan()
        self.update()

    def filter_rows(self):
        if not hasattr(self, "hide_breaks"):
            return
        visible = 0
        previous_group = None
        for row in self.rows.values():
            show = matches(row.event, self.schedule, self.state.completed,
                           query=self.agenda_search.get_text(),
                           subject=self.subject_keys[self.subject_filter.get_selected()],
                           status=("all", "pending", "done")[self.status_filter.get_selected()],
                           hide_breaks=self.hide_breaks.get_active())
            row.set_visible(show)
            group = row.event.subject if row.event.kind == "study" else row.event.kind
            header_group = group if show and hasattr(self, "group_subjects") and self.group_subjects.get_active() and group != previous_group else None
            if header_group is not None and getattr(row,"header_group",None) != header_group:
                heading = box(spacing=3, css="checklist-heading")
                heading.append(label(self.schedule.name(row.event) if row.event.kind == "study" else
                                     "الامتحانات" if row.event.kind == "exam" else "الاحتياط" if row.event.kind == "reserve" else "فواصل الصلاة والراحة", "card-heading"))
                if row.event.kind == "study":
                    heading.append(label(subject_badges(self.schedule,row.event.subject), "subject-tag"))
                row.set_header(heading)
            elif header_group is None and getattr(row,"header_group",None) is not None:
                row.set_header(None)
            row.header_group = header_group
            if show:
                previous_group = group
            visible += show
        self.agenda_result.set_text("عرض " + ar(visible) + " من " + ar(len(self.rows)) + " جلسة وموعد · " + date_text(self.display_day))
        self.agenda_empty.set_visible(bool(self.rows) and visible == 0)
        self.agenda.set_visible(not self.rows or visible > 0)
        self.previous_day.set_sensitive(self.display_day > self.days[0])
        self.next_day.set_sensitive(self.display_day < self.days[-1])

    def celebrate(self, before_badges, was_secured):
        new_badges = self.analytics.earned_badges(self.app.now()) - before_badges
        if new_badges:
            title = next(badge.title for badge in BADGES if badge.key in new_badges)
            self.toast("محطة جديدة: " + title + " ★")
        elif not was_secured and self.analytics.streak(self.app.now())["today"]:
            self.toast("حُفظ التزام اليوم. خطوة جديدة في سلسلتك!")
        else:
            self.toast("حُفظ إنجازك. خطوة أخرى إلى الأمام.")

    def toggle_complete(self, check, event):
        if check.get_active() != (event.id in self.state.completed):
            try:
                before = self.analytics.earned_badges(self.app.now())
                secured = bool(self.analytics.streak(self.app.now())["today"])
                self.state.mark(event.id, check.get_active(), self.app.now())
                if check.get_active():
                    self.celebrate(before, secured)
            except OSError as exc:
                self.toast("تعذّر حفظ الإنجاز: " + str(exc))
            self.update()

    def active_work(self):
        manual = self.state.manual
        event = self.schedule.by_id[manual.event_id] if manual else self.schedule.at(self.app.now())
        return event if event and event.is_work else None

    def mark_current(self, *_):
        event = self.active_work()
        if event:
            manual = self.state.manual
            if manual and manual.confirmed:
                return
            before = self.analytics.earned_badges(self.app.now())
            secured = bool(self.analytics.streak(self.app.now())["today"])
            if manual and event.id in self.state.completed and event.kind == "study":
                self.state.record_manual_review(self.app.now())
            else:
                self.state.mark(event.id, True, self.app.now())
                if manual:
                    manual.confirmed = True
                    self.state.save()
            self.celebrate(before, secured)
            self.update()

    def start_current(self, *_):
        event = self.active_work()
        if event:
            self.begin_manual(event)

    def begin_manual(self, event):
        def start():
            self.state.manual = ManualTimer.start(event, self.app.now())
            self.app.manual_alerted = False
            self.state.save()
            self.toast("بدأت جلسة التعويض. مواعيد الجدول ثابتة.")
            self.update()
        if self.state.manual and self.state.manual.remaining(self.app.now()) > 0:
            dialog = Adw.AlertDialog(heading="استبدال جلسة التعويض؟", body="سيُصفَّر مؤقت التعويض الحالي وتبدأ الجلسة التي اخترتها.")
            dialog.add_css_class("brand-dialog")
            dialog.add_response("cancel", "رجوع")
            dialog.add_response("replace", "ابدأ الجلسة الجديدة")
            dialog.set_response_appearance("replace", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("cancel")
            dialog.set_close_response("cancel")
            dialog.connect("response", lambda _, response: start() if response == "replace" else None)
            dialog.present(self)
        else:
            start()

    def pause_manual(self, *_):
        manual = self.state.manual
        if manual:
            manual.resume(self.app.now()) if manual.paused else manual.pause(self.app.now())
            self.state.save()
            self.update()

    def return_to_schedule(self, *_):
        self.state.manual = None
        self.state.save()
        self.app.manual_alerted = False
        self.update()

    def show_event(self, event):
        dialog = Adw.Dialog(title=self.schedule.name(event), content_width=520, content_height=700)
        dialog.add_css_class("brand-dialog")
        layout = box(spacing=0)
        layout.append(Adw.HeaderBar())
        content = box(spacing=12)
        margins(content, 24)
        content.append(label(self.schedule.name(event), "title-1"))
        content.append(label(f"{date_text(event.start.date())} · {clock_text(event.start)} إلى {clock_text(event.end)} · {duration_text(event.minutes)}", "subtitle"))
        content.append(label(event.title, "title-3"))
        if event.id in self.schedule.retired_work_ids:
            content.append(label("هذه مهمة من الجدول السابق. محتواها موزع على أجزاء في الجدول الجديد، وسجلها محفوظ للرجوع إليه.", "footer-note"))
        if event.review_only:
            content.append(label("تثبيت إضافي: يُحتسب في الالتزام وإنجاز اليوم، دون تكرار احتسابه في نسبة المقرر.", "footer-note"))
        if event.pages:
            content.append(label(event.pages))
        content.append(label("المطلوب: " + event.target))
        if event.subject and event.kind == "study":
            content.append(label(subject_badges(self.schedule,event.subject), "subject-tag"))
        if event.is_work:
            if event.kind == "study":
                content.append(button("أسئلة كتابة لهذه المادة" if self.schedule.subjects[event.subject].get("study_mode") == "writing_only" else "نماذج وأسئلة لهذه المادة",
                                      lambda *_: (dialog.close(), self.resources_page.show_subject(event.subject))))
            check = Gtk.CheckButton(label="تمت مراجعة هذه الجلسة")
            check.set_active(event.id in self.state.completed)
            check.connect("toggled", self.toggle_complete, event)
            content.append(check)
            if event.kind == "study":
                content.append(Gtk.Separator())
                content.append(label("كيف كان فهمك؟", "title-3"))
                values = ("unset", "secure", "review", "difficult")
                review = self.state.review_for(event.id)
                writing = self.schedule.subjects[event.subject].get("study_mode") == "writing_only"
                rating = Gtk.DropDown.new_from_strings(["لم أحدد بعد", "فهم جيد", "أحتاج مراجعة", "يحتاج تدريب كتابة" if writing else "ضعيف / يحتاج إعادة قراءة الكتاب"])
                rating.set_selected(values.index(review.get("confidence", "unset")))
                rating.set_tooltip_text("تقييم فهم هذه الجلسة")
                content.append(rating)
                content.append(label("ملاحظة لنفسك أو خطأ تريد الرجوع إليه", "subtitle"))
                notes = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=10, bottom_margin=10, left_margin=10, right_margin=10)
                notes.get_buffer().set_text(review.get("note", ""))
                notes_scroll = Gtk.ScrolledWindow(min_content_height=85, hscrollbar_policy=Gtk.PolicyType.NEVER)
                notes_scroll.add_css_class("notes-input")
                notes_scroll.set_child(notes)
                content.append(notes_scroll)
                counter = label("حتى ١٢٠٠ حرف · تُحفظ عند الضغط على الزر أدناه", "footer-note")
                content.append(counter)
                def save_review(*_):
                    buffer = notes.get_buffer()
                    note = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)
                    if len(note) > 1200:
                        counter.set_text("الملاحظة أطول من ١٢٠٠ حرف؛ اختصرها ثم احفظها.")
                        return
                    before = self.analytics.earned_badges(self.app.now())
                    self.state.set_review(event.id, values[rating.get_selected()], note)
                    self.app.refresh_weak_plan()
                    newly_earned = self.analytics.earned_badges(self.app.now()) - before
                    message = "حُفظ تقييمك وملاحظتك."
                    if newly_earned:
                        message += " محطة جديدة: " + next(b.title for b in BADGES if b.key in newly_earned)
                    self.toast(message)
                    self.update()
                    dialog.close()
                save_button = button("حفظ التقييم والملاحظة", save_review, "suggested-action pill")
                content.append(save_button)
                dialog.rating_dropdown = rating
                dialog.note_view = notes
                dialog.save_review_button = save_button
            content.append(button("ابدأ جلسة تعويض كاملة", lambda *_: (dialog.close(), self.begin_manual(event)), "suggested-action pill"))
            content.append(label("يمكن إيقاف التعويض واستئنافه. لا تتغير مواعيد الجدول الأصلي.", "footer-note"))
        content_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        content_scroll.set_child(content)
        layout.append(content_scroll)
        dialog.set_child(layout)
        dialog.present(self)

    def on_mapped(self, *_):
        renderer = self.get_native().get_renderer()
        LOG.info("Main window renderer: %s", renderer.__gtype__.name)
        self.update()

    def update(self, now=None, timer_view=None):
        now = now if now is not None else self.app.now()
        view = timer_view if timer_view is not None else self.app.current_timer_view(now)
        if now.date() != self.last_today:
            followed_today = self.display_day == self.clamp_day(self.last_today)
            self.last_today = now.date()
            if followed_today:
                self.day_picker.set_selected(self.days.index(self.clamp_day(now.date())))
        caption=self.schedule.data.get('student_label','الصف الحادي عشر · السيب')
        self.date_label.set_text(date_text(now.date()) + " " + ar(now.year) + (' · '+caption if caption else ''))
        self.clock_label.set_text(clock_text(now))
        current = self.schedule.at(now)
        upcoming = self.schedule.next(now)
        manual = self.state.manual
        event = self.schedule.by_id[manual.event_id] if manual else current
        kind = "manual" if manual else event.kind if event else "waiting"
        key = (kind, event.id if event else None, upcoming.id if upcoming else None, bool(manual and manual.paused))
        if key != self.last_key:
            for cls in ("break-mode", "exam-mode", "waiting-mode", "manual-mode"):
                self.hero.remove_css_class(cls)
            if kind in ("break", "exam", "waiting", "manual"):
                self.hero.add_css_class(kind + "-mode")
            if event:
                mode = "تعويض يدوي · مواعيد الجدول ثابتة" if manual else "فاصل للصلاة والراحة" if event.kind == "break" else "موعد امتحان" if event.kind == "exam" else "متابعة تلقائية للجدول"
                if event.review_only:
                    mode += " · تثبيت إضافي"
                self.mode_label.set_text(mode)
                self.subject_label.set_text(self.schedule.name(event))
                self.topic_label.set_text(event.title if event.is_work else "خذ وقتك للراحة والصلاة" if event.kind == "break" else "بالتوفيق في امتحانك")
                self.pages_label.set_text(event.pages)
                self.pages_label.set_visible(bool(event.pages))
                self.target_label.set_text("الهدف: " + event.target if event.is_work else event.target)
                self.range_label.set_text(duration_text(event.minutes) if manual else f"{clock_text(event.start)} إلى {clock_text(event.end)}")
            else:
                self.mode_label.set_text("متابعة تلقائية للجدول")
                self.subject_label.set_text("أضف جلستك الأولى من تعديل الخطة" if not self.schedule.events else "استعدّ للجلسة القادمة" if upcoming else "اكتملت مواعيد الخطة")
                self.topic_label.set_text(self.schedule.name(upcoming) if upcoming else "يمكنك تعويض أي جلسة من القائمة أدناه")
                self.pages_label.set_text(upcoming.pages if upcoming else "")
                self.pages_label.set_visible(bool(upcoming and upcoming.pages))
                self.target_label.set_text(upcoming.title if upcoming else "إنهاء المؤقت لا يعني اكتمال المراجعة؛ سجّل ما أنجزته بنفسك.")
                self.range_label.set_text(clock_text(upcoming.start) if upcoming else "")
            self.last_key = key
        remaining = view["remaining"]
        self.progress.set_fraction(view["fraction"])
        if manual:
            self.timer_caption.set_text("متوقف مؤقتًا" if manual.paused else "انتهى وقت التعويض · سجّل إنجازك ثم عُد للجدول" if remaining == 0 else "المتبقي من جلسة التعويض")
            self.pause_button.set_label("استئناف" if manual.paused else "إيقاف مؤقت")
            self.pause_button.set_sensitive(remaining > 0)
        elif event:
            self.timer_caption.set_text("المتبقي حتى نهاية الامتحان" if event.kind == "exam" else "المتبقي من الاستراحة" if event.kind == "break" else "المتبقي من الجلسة")
        elif upcoming:
            self.timer_caption.set_text("حتى " + date_text(upcoming.start.date()) + " · " + clock_text(upcoming.start))
        else:
            self.timer_caption.set_text("انتهت آخر مواعيد الامتحانات")
        self.timer_label.set_text(view["timer"])
        work = event and event.is_work
        self.done_button.set_visible(bool(work))
        if manual:
            self.done_button.set_label("حُفظت الجلسة ✓" if manual.confirmed else "سجّل مراجعة إضافية" if work and event.id in self.state.completed else "تمت المراجعة")
            self.done_button.set_sensitive(bool(work and not manual.confirmed))
        else:
            self.done_button.set_label("تم إنجازها ✓" if work and event.id in self.state.completed else "تمت المراجعة")
            self.done_button.set_sensitive(bool(work and event.id not in self.state.completed))
        self.pause_button.set_visible(bool(manual))
        self.return_button.set_visible(bool(manual))
        self.restart_button.set_visible(bool(work and not manual))
        if manual and current:
            self.next_label.set_text("الآن في الجدول الأصلي: " + self.schedule.name(current) + " · حتى " + clock_text(current.end))
        else:
            next_text = (self.schedule.name(upcoming) + " · " + date_text(upcoming.start.date()) + " · " + clock_text(upcoming.start)) if upcoming else "انتهت مواعيد الخطة. بالتوفيق!"
            next_work = self.schedule.next(now, work_only=True)
            if upcoming and upcoming.kind == "break" and next_work:
                next_text += "\nبعدها: " + self.schedule.name(next_work) + " · " + clock_text(next_work.start) + " · " + next_work.pages
            self.next_label.set_text(next_text)
        historical = self.display_day.isoformat() in self.schedule.data.get("historical_day_tasks", {})
        daily_work = [e for e in self.schedule.on(self.display_day) if e.is_work and (historical or e.id not in self.schedule.retired_work_ids)]
        done = sum(e.id in self.state.completed for e in daily_work)
        self.stat_values[0].set_text(ar(done) + " من " + ar(len(daily_work)))
        self.stat_values[1].set_text(duration_text(sum(e.minutes for e in daily_work if e.id not in self.state.completed)))
        core_total = self.analytics.total()
        self.stat_values[2].set_text(ar(core_total["done"]) + " من " + ar(core_total["total"]))
        self.daily_progress.set_fraction(done / len(daily_work) if daily_work else 0)
        for event_id, row in self.rows.items():
            event_row = row.event
            is_current = current and current.id == event_id
            row.add_css_class("current") if is_current else row.remove_css_class("current")
            complete = event_id in self.state.completed
            needs_review = self.state.review_for(event_id).get("confidence") in {"review", "difficult"}
            status = "الآن" if is_current else "للتثبيت" if needs_review else "تمّت ✓" if complete else "للتعويض" if event_row.is_work and event_row.end <= now else ""
            if event_id in self.schedule.retired_work_ids and not complete:
                status = "أعيد توزيعها"
            row.add_css_class("completed") if complete else row.remove_css_class("completed")
            self.row_status[event_id].set_text(status)
            if event_id in self.row_weak and self.row_weak[event_id].get_active() != needs_review:
                self.row_weak[event_id].set_active(needs_review)
            if event_id in self.row_checks and self.row_checks[event_id].get_active() != complete:
                self.row_checks[event_id].set_active(complete)
        exam = self.schedule.next_exam(now)
        for item,card,countdown in self.exam_cards.values():
            card.set_visible(item.end > now)
            countdown.set_text(exam_countdown(item,now))
        self.exam_expander.set_label("التالي: " + self.schedule.name(exam) + " · " + exam_countdown(exam,now) if exam else "اكتملت مواعيد الامتحانات")
        waiting = len(self.app.weak_planner.waiting)
        self.weak_queue_label.set_text("طلبات إعادة قراءة بلا موعد متاح قبل الامتحان: " + ar(waiting) + " · افتح تفاصيلها لبدء مراجعة يدوية." if waiting else
                                      "زر ↻ يحدد موضعًا ضعيفًا؛ يُحجز تلقائيًا احتياط مدته ٢٠ دقيقة قبل امتحانه. علامة الإنجاز لا تُفعّل تلقائيًا.")
        self.exam_label.set_text("الامتحان القادم: " + self.schedule.name(exam) + " · " + date_text(exam.start.date()) + " · " + clock_text(exam.start) if exam else "انتهت مواعيد الامتحانات في هذه الخطة.")
        self.background_note.set_visible(self.state.data["background"])
        self.filter_rows()
        progress_key = (self.state.revision, now.date(), current.id if current else None,
                        upcoming.id if upcoming else None)
        if progress_key != self.last_progress_key:
            self.streak_panel.refresh(self.analytics, now)
            self.progress_page.refresh(self.analytics, now)
            self.last_progress_key = progress_key
        if timer_view is None:
            # User actions (pause, resume, restore window) publish this exact
            # frame immediately rather than waiting for the next periodic tick.
            self.app.publish_floating(view)


class StudyApp(Adw.Application):
    def __init__(self, options):
        flags = Gio.ApplicationFlags.NON_UNIQUE if options.preview_at or options.smoke_test else Gio.ApplicationFlags.DEFAULT_FLAGS
        super().__init__(application_id=APP_ID, flags=flags)
        self.options = options
        state_dir = prepare_data_dir(ROOT,options.state_dir)
        self.plan_store=PlanStore(ROOT/'schedule.json',state_dir)
        self.schedule = Schedule(self.plan_store.current_path())
        self.state = State(state_dir / "state.json", self.schedule)
        self.weak_planner = WeakReviewPlanner(self.schedule, self.state)
        self.alerts = Alerts(self.schedule, self.state)
        self.window = None
        self.floating_manager = FloatingManager(self)
        self.floating_feedback = {"id": 0, "message": ""}
        self.floating_settings = {}
        self.manual_alerted = False
        self.preview_now = datetime.fromisoformat(options.preview_at).astimezone(ZONE) if options.preview_at else None
        self.is_test = bool(options.preview_at or options.smoke_test)
        self.weak_planner.refresh(self.now())
        self.set_resource_base_path("/local/om/StudyTimer")

    def now(self):
        return self.preview_now or datetime.now(ZONE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.apply_theme()
        if self.is_test and self.options.preview_theme:
            scheme = Adw.ColorScheme.FORCE_LIGHT if self.options.preview_theme == "light" else Adw.ColorScheme.FORCE_DARK
            Adw.StyleManager.get_default().set_color_scheme(scheme)
        GLib.set_application_name(NAME)
        Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL)
        Gtk.Window.set_default_icon_name(APP_ID)
        provider = Gtk.CssProvider()
        provider.load_from_path(str(ROOT / "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(ROOT / "assets"))
        actions = {"show": lambda *_: self.show_focus(), "quit": lambda *_: self.quit_safely(),
                   "preferences": lambda *_: self.preferences(), "compact": lambda *_: self.show_compact(),
                   "pdf": lambda *_: self.open_pdf(), "pdf-daily": lambda *_: self.open_pdf(daily=True), "help": lambda *_: self.show_help(),
                   "about": lambda *_: self.show_about(), "milestones": lambda *_: self.show_milestones(),
                   "resources": lambda *_: self.show_resources(),
                   "edit-plan": lambda *_: self.edit_plan(),
                   "test-notification": lambda *_: self.test_notification(),
                   "search": lambda *_: (self.show_window(), self.window.search_agenda())}
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        self.floating_action = Gio.SimpleAction.new_stateful("floating", None, GLib.Variant("b", self.state.data["floating_enabled"]))
        self.floating_action.connect("activate", lambda *_: self.set_floating(not self.state.data["floating_enabled"]))
        self.floating_action.connect("change-state", lambda _, value: self.set_floating(value.get_boolean()))
        self.add_action(self.floating_action)
        self.floating_state_action = Gio.SimpleAction.new_stateful("floating-state", None, GLib.Variant("s", "{}"))
        self.floating_state_action.connect("change-state", lambda *_: None)
        self.add_action(self.floating_state_action)
        commands = Gio.SimpleAction.new("floating-command", GLib.VariantType.new("(ss)"))
        commands.connect("activate", self.on_floating_command)
        self.add_action(commands)
        self.set_accels_for_action("app.quit", ["<Primary>q"])
        self.set_accels_for_action("app.preferences", ["<Primary>comma"])
        self.set_accels_for_action("app.floating", ["<Primary>m"])
        self.set_accels_for_action("app.search", ["<Primary>f"])
        self.set_accels_for_action("app.resources", ["<Primary>l"])
        self.set_accels_for_action("app.edit-plan", ["<Primary>e"])
        self.hold()
        self.state.save()
        self.publish_floating()
        self.tick_source = GLib.timeout_add_seconds(1, self.tick)

    def do_activate(self):
        if not self.options.background:
            self.show_window()
            if self.is_test:
                if self.options.preview_width:
                    self.window.set_default_size(self.options.preview_width, 900)
                if self.options.preview_view == "about":
                    self.show_about()
                elif self.options.preview_view == "settings":
                    self.preferences()
                elif self.options.preview_view == "review":
                    self.window.show_event(self.schedule.events[0])
                elif self.options.preview_view == "milestones":
                    self.show_milestones()
                elif self.options.preview_view == "editor":
                    self.edit_plan()
                else:
                    self.window.views.set_visible_child_name(self.options.preview_view)
        self.options.background = False
        if self.options.floating:
            self.options.floating = False
            self.set_floating(True)
        self.tick()
        if self.options.smoke_test:
            GLib.timeout_add(900, self.smoke_test)
        elif self.options.capture:
            GLib.timeout_add(1200, self.capture)
        if self.options.quit_after:
            GLib.timeout_add(int(self.options.quit_after * 1000), lambda: (self.quit_safely(), False)[1])

    def show_window(self):
        created = self.window is None
        if self.window is None:
            self.window = StudyWindow(self)
        else:
            self.window.update()
        self.window.present()
        if created:
            def initial_focus():
                self.window.set_focus(self.window.menu_button)
                self.window.scroller.get_vadjustment().set_value(0)
                return False
            GLib.idle_add(initial_focus)
        if not self.is_test:
            self.withdraw_notification("background")

    def show_focus(self):
        self.show_window()
        self.window.go_today()
        self.window.scroller.get_vadjustment().set_value(0)

    def show_milestones(self):
        self.show_window()
        self.window.progress_page.show_milestones()

    def show_resources(self):
        self.show_window()
        self.window.resources_page.show_subject()

    def edit_plan(self):
        self.show_window()
        PlanEditor(self).present()

    def reload_plan(self):
        self.state.save()
        new_schedule=Schedule(self.plan_store.current_path())
        new_state=State(self.state.path,new_schedule)
        old=self.window
        previous_view=old.views.get_visible_child_name() if old else 'focus'
        width,height=(old.get_width(),old.get_height()) if old else (1080,900)
        if old:
            old.resources_page.closed=True
            self.reusable_browser=old.resources_page.browser
            old.resources_page.content.remove(self.reusable_browser)
        self.schedule=new_schedule;self.state=new_state
        self.weak_planner=WeakReviewPlanner(self.schedule,self.state)
        self.weak_planner.refresh(self.now())
        self.alerts=Alerts(self.schedule,self.state)
        self.window=StudyWindow(self)
        if hasattr(self,'reusable_browser'):del self.reusable_browser
        self.window.set_default_size(max(560,width),max(520,height))
        self.window.views.set_visible_child_name(previous_view)
        self.window.present()
        if old:
            Adw.StyleManager.get_default().disconnect(old.theme_handler)
            old.destroy()
        self.publish_floating()
        self.window.toast('حُفظت الخطة وطُبّقت. السجل وملفاتك محفوظة.')
        return False

    def refresh_weak_plan(self):
        changed = self.weak_planner.refresh(self.now())
        if changed and self.window:
            self.window.analytics = Progress(self.schedule,self.state)
            self.window.last_key = None
            self.window.last_progress_key = None
            self.window.rebuild_agenda()
        return changed

    def tick(self):
        try:
            now = self.now()
            self.refresh_weak_plan()
            if not self.is_test:
                for notice in self.alerts.poll(now):
                    self.notify("schedule", notice.title, notice.body)
            manual = self.state.manual
            if manual and manual.remaining(now) == 0 and not manual.paused and not self.manual_alerted:
                event = self.schedule.by_id[manual.event_id]
                key = f"manual:{manual.event_id}:{manual.deadline.isoformat()}:end"
                if key not in self.state.announced:
                    self.notify("manual", "انتهى وقت التعويض", self.schedule.name(event) + " · سجّل إنجازك ثم عُد إلى الجدول.")
                    self.state.announced.add(key)
                    self.state.save()
                self.manual_alerted = True
            view = self.current_timer_view(now)
            try:
                if self.window:
                    self.window.update(now, view)
            finally:
                self.publish_floating(view)
            if not self.floating_manager.sync(self.state.data["floating_enabled"]):
                self.state.data["floating_enabled"] = False
                self.state.save()
                self.floating_action.set_state(GLib.Variant("b", False))
                self.sync_floating_settings()
                LOG.error("Could not run the pinned companion")
                if self.window:
                    self.window.toast("تعذّر فتح النافذة العائمة. حاول تشغيلها مرة أخرى من القائمة.")
            # Background launch after the fixed plan ends need not stay running.
            if not self.window and not manual and (not self.schedule.events or now >= self.schedule.events[-1].end):
                self.quit_safely()
                return False
        except Exception:
            LOG.exception("Timer tick failed")
        return True

    def notify(self, key, title, body, sound=True):
        if self.is_test or not self.state.data["notifications"]:
            return
        notice = Gio.Notification.new(title)
        notice.set_body(body)
        notice.set_icon(Gio.ThemedIcon.new(APP_ID))
        notice.set_default_action("app.show")
        notice.add_button("عرض المؤقت", "app.show")
        notice.set_priority(Gio.NotificationPriority.HIGH)
        self.send_notification(key, notice)
        LOG.info("Notification submitted: %s", title)
        # Respect GNOME's Do Not Disturb before playing our optional sound.
        if sound and self.state.data["sound"]:
            try:
                settings = Gio.Settings.new("org.gnome.desktop.notifications")
                if settings.get_boolean("show-banners"):
                    subprocess.Popen(["canberra-gtk-play", "-i", "complete", "-d", "انتهاء جلسة المذاكرة"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (GLib.Error, OSError):
                pass

    def test_notification(self):
        self.notify("test", "خُطوة جاهز معك", "هذا تنبيه تجريبي. ستصلك المادة والصفحات والوقت المتبقي عند مواعيدها.")
        if self.window:
            self.window.toast("أُرسل تنبيه تجريبي. عرض الإشعارات يخضع لإعدادات GNOME وعدم الإزعاج.")

    def preferences(self):
        self.show_window()
        dialog = Adw.PreferencesDialog(title="إعدادات خُطوة")
        dialog.add_css_class("brand-dialog")
        dialog.add_css_class("khutwa-settings")
        page = Adw.PreferencesPage()
        identity = Adw.PreferencesGroup(title=NAME + " · " + TAGLINE)
        identity_row = Adw.ActionRow(title=IDENTITY["descriptor_ar"], subtitle="خطوة واضحة، إنجاز صادق، وعودة ممكنة.")
        identity_image = Gtk.Image.new_from_file(str(ROOT / "brand/assets/khutwa-icon-32.png"))
        identity_image.set_pixel_size(32)
        identity_row.add_prefix(identity_image)
        identity.add(identity_row)
        page.add(identity)
        planning=Adw.PreferencesGroup(title='المواد والجدول والذكاء الاصطناعي')
        edit=Adw.ActionRow(title='تعديل الخطة أو توليد جدول من Gemini',subtitle='أضف المواد والامتحانات، عدّل الأوقات، أو ولّد مسودة · Ctrl+E',activatable=True)
        edit.connect('activated',lambda *_:(dialog.close(),self.edit_plan()))
        planning.add(edit);page.add(planning)
        appearance = Adw.PreferencesGroup(title="المظهر")
        theme = Adw.ComboRow(title="ألوان التطبيق", subtitle="اختر المظهر الأنسب لمذاكرتك.",
                             model=Gtk.StringList.new(["حسب النظام", "فاتح", "داكن"]))
        theme.set_selected(("system", "light", "dark").index(self.state.data["theme"]))
        theme.connect("notify::selected", self.change_theme)
        appearance.add(theme)
        page.add(appearance)
        floating = Adw.PreferencesGroup(title="النافذة العائمة")
        for key, title, subtitle in (("floating_enabled", "إظهار المؤقت العائم", "المادة والصفحات والوقت المتبقي في نافذة صغيرة. الاختصار: Ctrl+M."),
                                     ("floating_above", "التثبيت فوق النوافذ", "يبقى ظاهرًا أثناء استخدام المتصفح والبرامج الأخرى.")):
            row = Adw.SwitchRow(title=title, subtitle=subtitle, active=self.state.data[key])
            row.connect("notify::active", self.change_floating_setting, key)
            self.floating_settings[key] = row
            floating.add(row)
        page.add(floating)
        group = Adw.PreferencesGroup(title="التنبيهات والتشغيل")
        entries = [("notifications", "تنبيهات سطح المكتب", "عند بدء المذاكرة والراحة، وقبل النهاية بخمس دقائق."),
                   ("sound", "صوت قصير مع التنبيه", "يحترم وضع عدم الإزعاج في GNOME."),
                   ("background", "متابعة العمل عند إغلاق النافذة", "للإيقاف الكامل استخدم «إنهاء التطبيق».")]
        for key, title, subtitle in entries:
            row = Adw.SwitchRow(title=title, subtitle=subtitle, active=self.state.data[key])
            row.connect("notify::active", self.change_setting, key)
            group.add(row)
        autostart = Adw.SwitchRow(title="ابدأ مع تسجيل الدخول", subtitle="يبدأ في الخلفية، ويتوقف تلقائيًا بعد انتهاء الخطة.", active=autostart_path().exists())
        autostart.connect("notify::active", self.change_autostart)
        group.add(autostart)
        test = Adw.ActionRow(title="اختبار التنبيه", subtitle="تأكد من ظهور الإشعار وسماع الصوت.", activatable=True)
        test.add_suffix(Gtk.Image.new_from_icon_name("notifications-symbolic"))
        test.connect("activated", lambda *_: self.test_notification())
        group.add(test)
        page.add(group)
        info = Adw.PreferencesGroup(title="الخطة المعتمدة")
        info.add(Adw.ActionRow(title=self.schedule.data['title'],subtitle=self.schedule.start_date.isoformat()+' – '+self.schedule.end_date.isoformat()+' · بتوقيت عُمان'))
        ranked=sorted((s for k,s in self.schedule.subjects.items() if k!='R' and not s.get('archived') and s.get('hardness_rank')),key=lambda s:s['hardness_rank'])
        info.add(Adw.ActionRow(title='ترتيب الصعوبة: ١ هو الأصعب',subtitle=' ← '.join(s['name'] for s in ranked) or 'يمكن تحديده من تعديل المواد.'))
        info.add(Adw.ActionRow(title="إعادة جدولة المواضع الضعيفة", subtitle="احتياط ٢٠ دقيقة يوميًا؛ الأقرب امتحانًا ثم الأصعب أولًا. إذا لم يتسع الاحتياط يظهر الطلب بلا موعد لبدء مراجعة يدوية."))
        info.add(Adw.ActionRow(title="السجل السابق محفوظ؛ قائمة الخطة الحالية جديدة", subtitle="لا تُحتسب مهام تقنية المعلومات السابقة كإنجاز لمهارات الإنجليزية. المواضيع والصفحات القديمة محفوظة بالأرشيف."))
        info.add(Adw.ActionRow(title="الحفظ على هذا الجهاز", subtitle="يُحفظ الإنجاز والإعدادات محليًا، ولا يحتاج التطبيق إلى الإنترنت."))
        page.add(info)
        dialog.add(page)
        dialog.present(self.window)

    def apply_theme(self):
        scheme = {"system": Adw.ColorScheme.DEFAULT,
                  "light": Adw.ColorScheme.FORCE_LIGHT,
                  "dark": Adw.ColorScheme.FORCE_DARK}[self.state.data["theme"]]
        Adw.StyleManager.get_default().set_color_scheme(scheme)

    def change_theme(self, row, _):
        self.state.data["theme"] = ("system", "light", "dark")[row.get_selected()]
        self.state.save()
        self.apply_theme()

    def change_setting(self, row, _, key):
        self.state.data[key] = row.get_active()
        self.state.save()
        if self.window:
            self.window.update()

    def change_autostart(self, row, _):
        try:
            set_autostart(row.get_active())
        except OSError as exc:
            self.window.toast("تعذّر تغيير التشغيل التلقائي: " + str(exc))

    def show_compact(self):
        self.set_floating(True)

    def current_timer_view(self, now=None):
        return timer_snapshot(self.schedule, self.state, now if now is not None else self.now(),
                              dark=Adw.StyleManager.get_default().get_dark())

    def publish_floating(self, timer_view=None):
        if timer_view is None:
            now = self.now()
            view = self.current_timer_view(now)
            if self.window:
                self.window.update(now, view)
        else:
            view = dict(timer_view)
        view["feedback"] = self.floating_feedback
        view["heartbeat"] = GLib.get_monotonic_time()
        self.floating_state_action.set_state(GLib.Variant("s", json.dumps(view, ensure_ascii=False)))

    def set_floating(self, enabled):
        self.state.data["floating_enabled"] = bool(enabled)
        self.state.save()
        self.floating_action.set_state(GLib.Variant("b", bool(enabled)))
        self.floating_manager.failed = False
        self.sync_floating_settings()
        self.publish_floating()
        if not self.floating_manager.sync(enabled):
            self.state.data["floating_enabled"] = False
            self.state.save()
            self.floating_action.set_state(GLib.Variant("b", False))
            self.sync_floating_settings()
            if self.window:
                self.window.toast("تعذّر فتح النافذة العائمة على جلسة العرض الحالية.")

    def sync_floating_settings(self):
        for key, row in self.floating_settings.items():
            if row.get_active() != self.state.data[key]:
                row.set_active(self.state.data[key])

    def change_floating_setting(self, row, _, key):
        if row.get_active() == self.state.data[key]:
            return
        if key == "floating_enabled":
            self.set_floating(row.get_active())
        else:
            self.state.data[key] = row.get_active()
            self.state.save()
            self.publish_floating()

    def on_floating_command(self, _, parameter):
        action, token = parameter.unpack()
        if action == "show":
            self.show_focus()
            return
        if action == "close":
            self.set_floating(False)
            return
        if action in ("pin-on", "pin-off"):
            self.state.data["floating_above"] = action == "pin-on"
            self.state.save()
            self.sync_floating_settings()
            self.publish_floating()
            return
        if action not in ("complete", "pause"):
            return
        analytics = Progress(self.schedule, self.state)
        before = analytics.earned_badges(self.now()) if action == "complete" else set()
        try:
            ok, message = session_command(self.schedule, self.state, self.now(), action, token)
            if ok and action == "complete":
                new_badges = analytics.earned_badges(self.now()) - before
                if new_badges:
                    message = "حُفظ إنجازك. محطة جديدة: " + next(b.title for b in BADGES if b.key in new_badges)
        except OSError:
            LOG.exception("Floating command could not save state")
            ok, message = False, "تعذّر حفظ الإنجاز الآن. حاول مرة أخرى."
        self.floating_feedback = {"id": self.floating_feedback["id"] + 1, "message": message, "ok": ok}
        self.publish_floating()

    def open_pdf(self, daily=False):
        path = ROOT / "assets" / ("study-plan-daily.pdf" if daily else "study-plan.pdf")
        try:
            if self.plan_store.path.exists():
                from export_plan import generate as export_current_plan
                output=self.state.path.parent/'exports'
                export_current_plan(self.schedule.path,output)
                path=output/path.name
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except (GLib.Error,OSError,ValueError,ImportError) as exc:
            self.show_window()
            self.window.toast("تعذّر فتح ملف الجدول: " + str(exc))

    def show_help(self):
        self.show_window()
        dialog = Adw.AlertDialog(heading="جدولك هو ساعة المؤقت", body="يتبع الوضع التلقائي الساعة الفعلية، وينتقل بين المواد والراحة دون تدخل. افتح التطبيق في أي وقت لتجد المؤقت في مكانه الصحيح.\n\n«تمت المراجعة» تحفظ الإنجاز؛ انتهاء الوقت وحده لا يسجّل إنجازًا. اختر أي جلسة من القائمة لتعويضها بمؤقت مستقل يدعم الإيقاف والاستئناف.\n\nتبقى التنبيهات تعمل عند إغلاق النافذة. لن تصلك تنبيهات أثناء إيقاف الجهاز أو نومه؛ عند إيقاظه يتابع الوقت الحالي.\n\nكل البيانات محلية. لا تُرسل أي معلومات إلى الإنترنت.")
        dialog.add_css_class("brand-dialog")
        dialog.set_body(dialog.get_body() + "\n\nالمؤقت العائم: من زر النافذة في الأعلى، أو Ctrl+M. زر «تثبيت» يُبقيه فوق النوافذ الأخرى. إغلاق العائمة لا يوقف مؤقت الجدول.")
        dialog.set_body(dialog.get_body() + "\n\nزاويتي: Ctrl+L لعرض موقع الوزارة داخل التطبيق. الموقع يدعم مرشحاته وروابطه، وتنزيل PDF يفتح اختيار المادة لحفظه في ملفاتي. النص والروابط يحتفظ بالقارئ والنسخة المحفوظة. زر بدء التدريب يستخدم جلسة تطبيق موجودة، والإنجليزية تبقى كتابة فقط.")
        dialog.add_response("ok", "فهمت")
        dialog.present(self.window)

    def show_about(self):
        self.show_window()
        dialog = Adw.Dialog(title="عن خُطوة", content_width=510, content_height=700)
        dialog.add_css_class("brand-dialog")
        layout = box(spacing=0)
        layout.append(Adw.HeaderBar())
        content = box(spacing=14)
        margins(content, 24)
        dark = Adw.StyleManager.get_default().get_dark()
        name = "khutwa-lockup-reversed.svg" if dark else "khutwa-lockup.svg"
        logo = Gtk.Picture.new_for_filename(str(ROOT / "brand/assets" / name))
        logo.set_content_fit(Gtk.ContentFit.CONTAIN)
        logo.set_can_shrink(True)
        logo.set_size_request(-1, 135)
        content.append(logo)
        content.append(label(IDENTITY["descriptor_ar"] + " · الإصدار " + VERSION, "subtitle", xalign=.5))
        for title, body in (("لماذا خُطوة؟", IDENTITY["purpose"]),
                            ("من تجربة الطالب في عُمان", IDENTITY["origin"]),
                            ("شخصيتنا", "رفيق هادئ ومنظم يشجع العودة بعد التعثر ويحترم وقتك."),
                            ("قيمنا", "الاستمرارية · الوضوح · صدق الإنجاز · التوازن · الخصوصية"),
                            ("دورنا في يومك", "تنظيم الجلسات، إظهار التقدّم، حفظ نقاط التثبيت، وتسهيل العودة."),
                            ("خصوصيتك", IDENTITY["data_policy"])):
            content.append(label(title, "title-3"))
            content.append(label(body))
        guide = ROOT / "brand" / "دليل_هوية_خطوة.pdf"
        def open_guide(*_):
            try:
                Gio.AppInfo.launch_default_for_uri(guide.as_uri(), None)
            except GLib.Error:
                self.window.toast("تعذّر فتح الدليل. يوجد داخل مجلد البرنامج.")
        content.append(button("فتح دليل الهوية الكامل", open_guide, "suggested-action pill"))
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroll.set_child(content)
        layout.append(scroll)
        dialog.set_child(layout)
        dialog.present(self.window)

    def quit_safely(self):
        self.floating_manager.stop()
        try:
            self.state.save()
            if not self.is_test:
                for key in ("background", "schedule", "manual", "test"):
                    self.withdraw_notification(key)
        except OSError:
            LOG.exception("Could not save state on exit")
        self.quit()

    def capture(self):
        try:
            # Snapshot this app's widget only, never the user's desktop.
            paintable = Gtk.WidgetPaintable.new(self.window)
            snapshot = Gtk.Snapshot.new()
            paintable.snapshot(snapshot, self.window.get_width(), self.window.get_height())
            node = snapshot.to_node()
            renderer = self.window.get_native().get_renderer()
            texture = renderer.render_texture(node, None)
            if not texture.save_to_png(self.options.capture):
                raise RuntimeError("Could not write capture")
            print("CAPTURE_OK", self.options.capture, flush=True)
        except Exception:
            LOG.exception("Capture failed")
            self.test_failed = True
        return False

    def smoke_test(self):
        try:
            window = self.window
            event = self.schedule.at(self.now())
            assert event and event.subject == "M" and event.kind == "study"
            assert window.subject_label.get_text() == self.schedule.name(event)
            window.begin_manual(event)
            window.pause_manual(); assert self.state.manual.paused
            window.pause_manual(); assert not self.state.manual.paused
            window.mark_current(); assert event.id in self.state.completed
            window.return_to_schedule()
            self.state.set_review(event.id, "difficult", "إشارة الجذر")
            self.refresh_weak_plan(); window.update()
            assert event.id in self.state.data["weak_assignments"].values()
            window.agenda_search.set_text("xyzmissing")
            window.filter_rows(); assert window.agenda_empty.get_visible()
            window.clear_filters()
            window.subject_filter.set_selected(window.subject_keys.index("M"))
            assert all(row.event.subject == "M" for row in window.rows.values() if row.get_visible())
            window.clear_filters()
            window.day_picker.set_selected(window.days.index(date(2026,12,30)))
            assert any(row.event.kind == "exam" and row.event.subject == "T" for row in window.rows.values())
            assert len(window.exam_cards) == 8
            window.go_today()
            window.show_event(event)
            review_dialog = window.get_visible_dialog()
            review_dialog.rating_dropdown.set_selected(1)
            review_dialog.note_view.get_buffer().set_text("تم تثبيت إشارة الجذر")
            review_dialog.save_review_button.emit("clicked")
            assert self.state.reviews[event.id]["confidence"] == "secure"
            assert event.id not in self.state.data["weak_assignments"].values()
            self.state.mark(event.id,False,self.now())
            window.update()
            window.views.set_visible_child_name("progress")
            self.preferences()
            window.get_visible_dialog().close()
            window.views.set_visible_child_name("focus")
            self.smoke_ok = True
            print("UI_SMOKE_OK: timer, pause/resume, explicit completion, weak rescheduling, search, subject filter, date navigation, exam cards, review save, progress, settings",flush=True)
            if self.options.capture:
                GLib.timeout_add(900,self.capture)
        except Exception:
            LOG.exception("UI smoke test failed")
            self.test_failed = True
        return False


def main():
    parser = argparse.ArgumentParser(description="خُطوة — رفيق المذاكرة والالتزام")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--floating", action="store_true", help="إظهار المؤقت العائم")
    parser.add_argument("--state-dir")
    parser.add_argument("--preview-at", help=argparse.SUPPRESS)
    parser.add_argument("--capture", help=argparse.SUPPRESS)
    parser.add_argument("--floating-capture", help=argparse.SUPPRESS)
    parser.add_argument("--floating-xid-file", help=argparse.SUPPRESS)
    parser.add_argument("--quit-after", type=float, help=argparse.SUPPRESS)
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--preview-view", choices=("focus", "progress", "resources", "editor", "about", "settings", "review", "milestones"), default="focus", help=argparse.SUPPRESS)
    parser.add_argument("--preview-width", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--preview-theme", choices=("light", "dark"), help=argparse.SUPPRESS)
    options = parser.parse_args()
    if (options.preview_at or options.smoke_test) and not options.state_dir:
        parser.error("Preview and tests require an isolated --state-dir")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if options.smoke_test and not options.preview_at:
        options.preview_at = "2026-12-17T08:10:00+04:00"
    if options.smoke_test and not options.quit_after:
        options.quit_after = 6
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        LOG.error("تعذّر الاتصال بالشاشة. شغّل التطبيق من جلسة سطح المكتب.")
        return 1
    app = StudyApp(options)
    code = app.run([sys.argv[0]])
    return 1 if getattr(app, "test_failed", False) or (options.smoke_test and not getattr(app, "smoke_ok", False)) else code


if __name__ == "__main__":
    raise SystemExit(main())
