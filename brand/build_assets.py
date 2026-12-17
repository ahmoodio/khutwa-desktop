#!/usr/bin/python3
"""Build self-contained vector wordmarks and PNG exports using local fonts."""
from pathlib import Path
import json
import cairo
import gi
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("Rsvg", "2.0")
from gi.repository import Pango, PangoCairo, Rsvg

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)


def rgb(value):
    return tuple(int(value[i:i+2], 16) / 255 for i in (1, 3, 5))


def icon_svg(background=True, ink="#9DD8BA", dot="#F2C17B"):
    base = '<rect x="8" y="8" width="112" height="112" rx="28" fill="#143D3A"/>' if background else ''
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">{base}<path d="M94 92 H74 V72 H54 V52 H34 V36" fill="none" stroke="{ink}" stroke-width="14" stroke-linejoin="round" stroke-linecap="round"/><circle cx="34" cy="18" r="7" fill="{dot}"/></svg>'


def png(svg_path, out, size):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    context = cairo.Context(surface)
    handle = Rsvg.Handle.new_from_file(str(svg_path))
    viewport = Rsvg.Rectangle()
    viewport.x, viewport.y, viewport.width, viewport.height = 0, 0, size, size
    handle.render_document(context, viewport)
    surface.write_to_png(str(out))


def draw_symbol(context, x, y, scale, ink, dot):
    context.save()
    context.translate(x, y)
    context.scale(scale, scale)
    context.set_source_rgb(*rgb(ink))
    context.set_line_width(14)
    context.set_line_cap(cairo.LINE_CAP_ROUND)
    context.set_line_join(cairo.LINE_JOIN_ROUND)
    context.move_to(94, 92)
    for point in [(74, 92), (74, 72), (54, 72), (54, 52), (34, 52), (34, 36)]:
        context.line_to(*point)
    context.stroke()
    context.set_source_rgb(*rgb(dot))
    context.arc(34, 18, 7, 0, 6.283185)
    context.fill()
    context.restore()


def arabic(context, value, right, top, size, color, bold=False):
    layout = PangoCairo.create_layout(context)
    font = Pango.FontDescription("Noto Sans Arabic " + ("Bold " if bold else "") + str(size))
    layout.set_font_description(font)
    layout.set_text(value, -1)
    width, height = layout.get_pixel_size()
    context.set_source_rgb(*rgb(color))
    context.move_to(right - width, top)
    PangoCairo.layout_path(context, layout)
    context.fill()


def lockup(name, dark=False, mono=False):
    ink = "#EDF5ED" if dark else "#143D3A"
    dot = ink if mono else "#F2C17B"
    for extension in ("svg", "png"):
        surface = cairo.SVGSurface(str(ASSETS / f"{name}.svg"), 440, 172) if extension == "svg" else cairo.ImageSurface(cairo.FORMAT_ARGB32, 880, 344)
        context = cairo.Context(surface)
        if extension == "png":
            context.scale(2, 2)
        draw_symbol(context, 306, 24, 1, ink, dot)
        arabic(context, "خُطوة", 292, 9, 54, ink, True)
        arabic(context, "تقدّم كل يوم", 289, 112, 18, ink)
        if extension == "png":
            surface.write_to_png(str(ASSETS / f"{name}.png"))
        surface.finish()


def main():
    app_icon = ASSETS / "khutwa-app-icon.svg"
    app_icon.write_text(icon_svg())
    for size in (24, 32, 48, 64, 128, 256, 512):
        png(app_icon, ASSETS / f"khutwa-icon-{size}.png", size)
    (ASSETS / "khutwa-symbol.svg").write_text(icon_svg(False, "#143D3A"))
    (ASSETS / "khutwa-symbol-reversed.svg").write_text(icon_svg(False, "#EDF5ED"))
    (ASSETS / "khutwa-symbol-mono.svg").write_text(icon_svg(False, "#143D3A", "#143D3A"))
    lockup("khutwa-lockup")
    lockup("khutwa-lockup-reversed", dark=True)
    lockup("khutwa-lockup-mono", mono=True)
    (ROOT.parent / "assets/local.om.StudyTimer.svg").write_text(app_icon.read_text())
    print("Built Khutwa icon and self-contained outlined Arabic wordmarks.")


if __name__ == "__main__":
    main()
