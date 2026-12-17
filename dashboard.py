"""Progress views, separate from timer controls and persistence."""
from datetime import timedelta
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango, GLib
from core import ar, date_text, clock_text, duration_text
from progress import BADGE_GROUPS
from study_plan import subject_badges


def text(value="", css="", xalign=0):
    widget = Gtk.Label(label=value, xalign=xalign, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
    for name in css.split():
        widget.add_css_class(name)
    return widget


def column(spacing=6, css=None):
    widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    if css:
        widget.add_css_class(css)
    return widget


def row(spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)


def clear(container):
    child = container.get_first_child()
    while child:
        next_child = child.get_next_sibling()
        container.remove(child)
        child = next_child


class StreakPanel(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.window = window
        self.add_css_class("streak-panel")
        self.set_size_request(270, -1)
        self.set_hexpand(False)
        heading = row()
        title = text("الستريك اليومي", "eyebrow")
        title.set_hexpand(True)
        heading.append(title)
        rules = Gtk.Button(icon_name="dialog-information-symbolic")
        rules.add_css_class("flat")
        rules.set_tooltip_text("كيف يُحسب الستريك؟")
        rules.connect("clicked", lambda *_: self.show_rules())
        heading.append(rules)
        self.append(heading)
        line = row(10)
        flame = Gtk.Image.new_from_file(str(Path(__file__).parent / "assets/streak-flame.svg"))
        flame.set_pixel_size(48)
        line.append(flame)
        self.number = text("٠", "streak-number")
        line.append(self.number)
        line.append(text("أيام دراسة\nمتتالية", "muted"))
        self.append(line)
        self.message = text("", "streak-message")
        self.message.set_max_width_chars(29)
        self.append(self.message)
        self.best = text("", "muted small")
        self.best.set_max_width_chars(30)
        self.append(self.best)
        self.days = row(5)
        self.days.set_homogeneous(True)
        self.append(self.days)
        self.append(Gtk.Separator())
        self.append(text("خطوتك التالية", "eyebrow"))
        self.next_title = text("", "card-heading")
        self.next_detail = text("", "muted small")
        self.next_detail.set_max_width_chars(29)
        self.append(self.next_title)
        self.append(self.next_detail)
        self.open_button = Gtk.Button(label="عرض الجلسة")
        self.open_button.add_css_class("pill")
        self.open_button.connect("clicked", lambda *_: window.show_event(self.next_event) if self.next_event else None)
        self.append(self.open_button)
        self.next_event = None

    def show_rules(self):
        dialog = Adw.AlertDialog(heading="خطوة كل يوم", body="يُحتسب يوم الالتزام عندما تؤكد إنجاز جلسة دراسية واحدة على الأقل، أو تسجّل مراجعة إضافية من المؤقت اليدوي.\n\nيُسجَّل الإنجاز بتاريخ اليوم الفعلي بتوقيت عُمان. التعويض لا يغيّر تاريخ الأيام السابقة، والضغط المتكرر لا يضاعف الإنجاز.\n\nيبقى ستريك الأمس ظاهرًا حتى نهاية اليوم. أيام الراحة والامتحانات التي لا تتضمن مذاكرة لا تقطع السلسلة. الاحتياط وحده لا يُحتسب.\n\nالستريك خطوة للاستمرار؛ متابعة خطة اليوم كاملة تظهر في شريط الإنجاز. إنجازات النسخة السابقة محفوظة، ويبدأ سجل الالتزام من الإنجازات ذات التاريخ المسجّل.")
        dialog.add_css_class("brand-dialog")
        dialog.add_response("ok", "فهمت")
        dialog.present(self.window)

    def refresh(self, progress, now):
        data = progress.streak(now)
        self.number.set_text(str(data["current"]))
        self.best.set_text("أطول سلسلة: " + ar(data["best"]) + " أيام · آخر ٧ أيام أدناه")
        if data["today"]:
            message = "حُفظ التزام اليوم. أكمل خطتك على مهل."
        elif now.date() not in progress.planned_days:
            message = "يوم بلا مذاكرة مجدولة؛ الراحة لا تقطع سلسلتك."
        elif data["current"]:
            message = "جلسة واحدة اليوم تواصل بها سلسلتك."
        else:
            message = "ابدأ بجلسة واحدة؛ كل خطوة تُحسب."
        self.message.set_text(message)
        clear(self.days)
        for i in range(6, -1, -1):
            day = now.date() - timedelta(days=i)
            item = text(ar(day.day), "mini-day", xalign=.5)
            if data["counts"][day]:
                item.add_css_class("achieved")
            elif day == now.date():
                item.add_css_class("today")
            item.set_tooltip_text(date_text(day) + " · " + ar(data["counts"][day]) + " جلسات مسجلة")
            self.days.append(item)
        self.next_event, reason = progress.recommendation(now)
        self.next_title.set_text(progress.schedule.name(self.next_event) if self.next_event else "خطتك بين يديك")
        self.next_detail.set_text(reason + (" · " + self.next_event.pages if self.next_event else ""))
        self.open_button.set_visible(self.next_event is not None)


class MilestonesPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.states = []
        self.rendered_keys = []
        self.group_keys = (None, *BADGE_GROUPS)
        heading = row(10)
        title = text("محطاتك", "section-title")
        title.set_hexpand(True)
        heading.append(title)
        self.count = text("", "milestone-count")
        heading.append(self.count)
        self.append(heading)
        self.append(text("كل خطوة محفوظة تُحسب. اختر ما يناسبك وتابع تقدّمك نحو المحطة التالية.", "muted small"))

        self.next_card = column(5, "milestone-next")
        self.next_title = text("", "card-heading")
        self.next_detail = text("", "small")
        self.next_bar = Gtk.ProgressBar()
        self.next_card.append(self.next_title)
        self.next_card.append(self.next_detail)
        self.next_card.append(self.next_bar)
        self.append(self.next_card)

        controls = row(12)
        controls.set_homogeneous(True)
        self.group_filter = Gtk.DropDown.new_from_strings(["كل المجالات", *BADGE_GROUPS.values()])
        self.status_filter = Gtk.DropDown.new_from_strings(["كل المحطات", "قيد الإنجاز", "المكتسبة"])
        for title, widget in (("المجال", self.group_filter), ("الحالة", self.status_filter)):
            field = column(5)
            field.set_hexpand(True)
            field.append(text(title, "eyebrow"))
            widget.set_tooltip_text("تصفية المحطات حسب " + title)
            field.append(widget)
            controls.append(field)
        self.append(controls)
        self.grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                min_children_per_line=1, max_children_per_line=3,
                                row_spacing=10, column_spacing=10)
        self.append(self.grid)
        self.empty = text("لا توجد محطات تطابق هذا الاختيار بعد. جرّب «كل المحطات».", "empty-state")
        self.append(self.empty)
        self.expand = Gtk.ToggleButton(label="عرض كل المحطات")
        self.expand.add_css_class("milestone-expand")
        self.append(self.expand)
        self.append(text("تُحتسب المحطات من إنجازك وملاحظاتك المحفوظة. تصحيح أي إنجاز يحدّث المحطات المرتبطة به.", "footer-note"))
        self.group_filter.connect("notify::selected", self.filter_changed)
        self.status_filter.connect("notify::selected", self.filter_changed)
        self.expand.connect("toggled", lambda *_: self.render())

    def filter_changed(self, *_):
        self.expand.set_active(False)
        self.render()

    def refresh(self, progress, now):
        self.states = progress.badge_states(now)
        self.count.set_text(ar(sum(item["earned"] for item in self.states)) + " من " + ar(len(self.states)) + " مكتسبة")
        pending = [item for item in self.states if not item["earned"]]
        if pending:
            nearest = max(pending, key=lambda item: item["fraction"])
            self.next_title.set_text("الأقرب إليك: " + nearest["badge"].title)
            self.next_detail.set_text(nearest["progress_text"] + " · " + nearest["badge"].requirement)
            self.next_bar.set_fraction(nearest["fraction"])
            self.next_bar.set_visible(True)
        else:
            self.next_title.set_text("كل محطاتك مكتسبة")
            self.next_detail.set_text("إنجازك محفوظ. واصل ما يفيد فهمك، وخذ وقتك للراحة.")
            self.next_bar.set_visible(False)
        self.render()

    def render(self):
        group = self.group_keys[self.group_filter.get_selected()]
        status = self.status_filter.get_selected()
        filtered = [item for item in self.states
                    if (group is None or item["badge"].group == group)
                    and (status == 0 or (status == 2) == item["earned"])]
        ordered = sorted(filtered, key=lambda item: (not item["earned"], -item["fraction"]))
        shown = ordered if self.expand.get_active() else ordered[:6]
        self.rendered_keys = [item["badge"].key for item in shown]
        clear(self.grid)
        for item in shown:
            badge = item["badge"]
            card = column(8, "badge-card")
            card.add_css_class("earned" if item["earned"] else "locked")
            card.set_tooltip_text(item["detail"] + "\n" + item["progress_text"])
            top = row(9)
            icon = Gtk.Image.new_from_icon_name(badge.icon)
            icon.set_pixel_size(25)
            top.append(icon)
            title = text(badge.title, "card-heading")
            title.set_hexpand(True)
            title.set_max_width_chars(24)
            top.append(title)
            card.append(top)
            description = text(badge.requirement, "badge-requirement small")
            description.set_max_width_chars(31)
            description.set_vexpand(True)
            card.append(description)
            card.append(text("✓ مكتسبة" if item["earned"] else "قيد الإنجاز", "badge-status small"))
            bar = Gtk.ProgressBar(fraction=item["fraction"])
            bar.add_css_class("badge-progress")
            card.append(bar)
            card.append(text(item["progress_text"], "badge-progress-label small"))
            self.grid.insert(card, -1)
        self.empty.set_visible(not filtered)
        self.grid.set_visible(bool(filtered))
        self.expand.set_visible(len(filtered) > 6)
        self.expand.set_label("عرض مختصر" if self.expand.get_active() else "عرض كل المحطات (" + ar(len(filtered)) + ")")


class ProgressPage(Gtk.ScrolledWindow):
    def __init__(self, window):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.window = window
        self.page = column(18, "page")
        self.page.append(text("خُطواتك تصنع تقدّمك", "brand"))
        self.page.append(text("راقب تقدّمك، ثم اختر خطوة صغيرة تواصل بها.", "subtitle"))
        self.stats = row(10)
        self.stat_values = []
        for title in ("الستريك الحالي", "أفضل سلسلة", "تقدّم الخطة"):
            card = column(3, "metric-card")
            card.set_hexpand(True)
            value = text("", "metric-number", xalign=.5)
            self.stat_values.append(value)
            card.append(value)
            card.append(text(title, "muted small", xalign=.5))
            self.stats.append(card)
        self.page.append(self.stats)

        calendar_card = column(10, "surface-card")
        calendar_card.append(text("تقويم الالتزام", "section-title"))
        calendar_card.append(text("الأخضر يوم مسجّل · الإطار يومك الحالي · الشرطة يوم بلا مذاكرة مجدولة", "muted small"))
        self.calendar = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                    min_children_per_line=3, max_children_per_line=9,
                                    row_spacing=8, column_spacing=8)
        calendar_card.append(self.calendar)
        self.page.append(calendar_card)

        self.milestones = MilestonesPanel()
        self.page.append(self.milestones)

        self.page.append(text("خطوة العودة", "section-title"))
        self.page.append(text("الأجزاء التي علّمتها للمراجعة والجلسات الفائتة، مرتبة بحسب قرب الامتحان.", "muted small"))
        self.revisit = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.revisit.add_css_class("agenda")
        self.revisit_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                                propagate_natural_height=True, max_content_height=300)
        self.revisit_scroll.set_child(self.revisit)
        self.page.append(self.revisit_scroll)

        self.page.append(text("تقدّم المواد", "section-title"))
        self.subjects = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                    min_children_per_line=1, max_children_per_line=2,
                                    row_spacing=10, column_spacing=10)
        self.page.append(self.subjects)
        self.page.append(text("النسبة لقائمة الخطة الحالية حسب دقائقها المقدّرة؛ الإنجازات والملاحظات السابقة محفوظة في السجل. المراجعات الإضافية والاحتياط لا يضاعفان النسبة.", "footer-note"))
        self.page.append(text("آخر ما أنجزته", "section-title"))
        self.history = column(6)
        self.page.append(self.history)
        self.legacy_note = text("إنجازات النسخة السابقة محفوظة ضمن تقدّم المواد؛ لا تُمنح لها تواريخ افتراضية في الستريك.", "footer-note")
        self.page.append(self.legacy_note)
        clamp = Adw.Clamp(maximum_size=1120, tightening_threshold=850)
        clamp.set_child(self.page)
        self.set_child(clamp)

    def refresh(self, progress, now):
        streak = progress.streak(now)
        total = progress.total()
        self.stat_values[0].set_text(ar(streak["current"]) + " أيام")
        self.stat_values[1].set_text(ar(streak["best"]) + " أيام")
        self.stat_values[2].set_text(ar(round(total["fraction"] * 100)) + "٪")
        clear(self.calendar)
        days = (progress.schedule.end_date - progress.schedule.start_date).days + 1
        for i in range(days):
            day = progress.schedule.start_date + timedelta(days=i)
            count = streak["counts"][day]
            tile = column(2, "calendar-day")
            tile.append(text(ar(day.day), "calendar-number", xalign=.5))
            tile.append(text("✓" if count else "—" if day not in progress.planned_days else "·", "small", xalign=.5))
            if count:
                tile.add_css_class("achieved")
            if day == now.date():
                tile.add_css_class("today")
            if day > now.date():
                tile.add_css_class("future")
            tile.set_tooltip_text(date_text(day) + " · " + ar(count) + " جلسات مسجلة")
            self.calendar.insert(tile, -1)
        self.milestones.refresh(progress, now)
        clear(self.revisit)
        pending = progress.revisit(now)
        if not pending:
            empty = text("قائمتك خفيفة الآن. من تفاصيل أي جلسة يمكنك تحديد الأجزاء التي تحتاج إلى تثبيت.", "empty-state")
            self.revisit.append(empty)
        for event, reason in pending:
            entry = Gtk.ListBoxRow()
            line = row(10)
            line.add_css_class("review-row")
            words = column(3)
            words.set_hexpand(True)
            words.append(text(progress.schedule.name(event) + " · " + reason, "card-heading"))
            words.append(text(event.title + " · " + event.pages, "muted small"))
            line.append(words)
            open_button = Gtk.Button(icon_name="go-previous-symbolic")
            open_button.add_css_class("flat")
            open_button.set_tooltip_text("عرض تفاصيل الجلسة")
            open_button.connect("clicked", lambda _, e=event: self.window.show_event(e))
            line.append(open_button)
            entry.set_child(line)
            self.revisit.append(entry)
        clear(self.subjects)
        for code, values in progress.subjects().items():
            card = column(8, "subject-card")
            card.add_css_class("subject-" + code.lower())
            top = row(8)
            title = text(values["name"], "card-heading")
            title.set_hexpand(True)
            top.append(title)
            top.append(text(ar(round(values["fraction"] * 100)) + "٪", "subject-percent"))
            card.append(top)
            card.append(text(subject_badges(progress.schedule,code), "subject-tag"))
            card.append(Gtk.ProgressBar(fraction=values["fraction"]))
            card.append(text(ar(values["done"]) + " من " + ar(values["total"]) + " خطوة من الخطة مكتملة", "muted small"))
            self.subjects.insert(card, -1)
        clear(self.history)
        records = progress.records(now)
        if not records:
            self.history.append(text("ستظهر هنا إنجازاتك بعد تأكيد أول جلسة. البداية متاحة اليوم.", "empty-state"))
        for record in records[:6]:
            event = record["event"]
            line = row(10)
            line.add_css_class("history-row")
            title = text(progress.schedule.name(event) + (" · مراجعة إضافية" if record["kind"] == "review" or event.review_only else " · جلسة مكتملة"), "card-heading")
            title.set_hexpand(True)
            line.append(title)
            line.append(text(date_text(record["time"].date()) + " · " + clock_text(record["time"]), "muted small"))
            self.history.append(line)
        legacy = any(e.id in progress.state.completed and "complete:" + e.id not in progress.state.activity for e in progress.study)
        self.legacy_note.set_visible(legacy)

    def show_milestones(self):
        self.window.views.set_visible_child_name("progress")
        def reveal():
            valid, bounds = self.milestones.compute_bounds(self.page)
            if valid:
                self.get_vadjustment().set_value(bounds.get_y())
            return False
        GLib.timeout_add(150, reveal)
