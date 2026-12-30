"""Local styling for interactive viewers. Export figures are unaffected."""

from functools import lru_cache

from matplotlib import colors, font_manager
from matplotlib.artist import Artist
from matplotlib.collections import PathCollection
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.text import Text
from matplotlib.transforms import Affine2D
from matplotlib.widgets import Button, TextBox, Slider, RangeSlider

from .viewer_icons import LineIcon


UI_BACKGROUND = "#edf0f3"
SURFACE = "#ffffff"
INK = "#202831"
MUTED = "#586775"
BORDER = "#cbd2da"
ACCENT = "#c7451b"
SOFT_ACCENT = "#fff0e7"
DISABLED = "#f1f3f5"
DISABLED_INK = "#86919c"
HEADER = "#1c242e"
CANVAS = "#151c25"
BUTTON_FONT_SIZE = 9.5
COMPACT_BUTTON_FONT_SIZE = 9
INPUT_FONT_SIZE = 9
LABEL_FONT_SIZE = 8.5
NAV_FONT_SIZE = 10.5


@lru_cache(maxsize=1)
def ui_font():
    available = font_manager.get_font_names()
    return next((name for name in ("Segoe UI", "DejaVu Sans") if name in available), "sans-serif")


def style_text(text):
    text.set_fontfamily(ui_fonts())
    if colors.to_rgba(text.get_color()) == (0, 0, 0, 1):
        text.set_color(INK)


@lru_cache(maxsize=1)
def ui_fonts():
    available = font_manager.get_font_names()
    return [ui_font(), *(f for f in ("Microsoft YaHei", "Noto Sans CJK SC") if f in available)]


def style_border(axes, color=BORDER):
    for spine in axes.spines.values():
        spine.set_color(color)
        spine.set_linewidth(.7)


def _control_surface(ax):
    # Keep one patch for both hit testing and Matplotlib's native hover/blit.
    ax.spines[:].set_visible(False)
    ax.patch = FancyBboxPatch((0, 0), 1, 1, transform=ax.transAxes,
                             boxstyle="round,pad=0,rounding_size=.15",
                             mutation_scale=.2, mutation_aspect=5, linewidth=.75)
    ax.patch.set_figure(ax.figure)


def _ellipsize(text, full, renderer, available, suffix=""):
    def fits(value):
        return renderer.get_text_width_height_descent(
            value + suffix, text.get_fontproperties(), False)[0] <= available
    if fits(full):
        return full + suffix
    low, high = 0, len(full)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(full[:middle] + "…"):
            low = middle
        else:
            high = middle - 1
    return full[:low] + "…" + suffix


class SourceLabel(Text):
    """Fit the filename to the header without losing the confirmed range."""

    def __init__(self, figure):
        super().__init__(.445, .968, "", va="center", fontsize=9,
                         color="#d0d9e2", parse_math=False, transform=figure.transFigure)
        self.name = self.range = ""
        figure.add_artist(self)

    def draw(self, renderer):
        self.set_text(_ellipsize(self, self.name, renderer, .36 * self.figure.bbox.width,
                                 self.range))
        super().draw(renderer)


class _ButtonLabel(Text):
    """Keep the chosen font size and abbreviate long labels at the current DPI."""

    def set_text(self, text):
        if not getattr(self, "_drawing", False):
            self._full_text = str(text) if text is not None else ""
        return super().set_text(text)

    def draw(self, renderer):
        left = self.get_position()[0] if self.get_ha() == "left" else 0
        available = (1 - left) * self.axes.bbox.width - renderer.points_to_pixels(6)
        super().set_text(_ellipsize(self, self._full_text, renderer, available))
        self._drawing = True
        try:
            super().draw(renderer)
        finally:
            self._drawing = False


class ThemedButton(Button):
    def __init__(self, ax, label, *, role="default", icon=None, **kwargs):
        self.role, self.selected, self.tint = role, False, None
        self.icon = None
        super().__init__(ax, label, **kwargs)
        _control_surface(ax)
        original = self.label
        self.label = _ButtonLabel(*original.get_position(), text=original.get_text())
        self.label.update_from(original)
        original.remove()
        ax.add_artist(self.label)
        self.label.set_parse_math(False)
        self.label.set_fontsize(BUTTON_FONT_SIZE)
        self.label.set_fontfamily(ui_fonts())
        if icon:
            self.add_icon(icon)
        self.refresh_style()

    def add_icon(self, name):
        inset = .13 if self.role == "open" else .096
        self.icon = LineIcon(name, (inset, .5), self.ax.transAxes, self.label.get_color())
        self.ax.add_artist(self.icon)
        self.label.set_x(inset * 1.95)
        self.label.set_ha("left")

    def set_active(self, active):
        super().set_active(active)
        if hasattr(self, "label"):
            self.refresh_style()

    def set_selected(self, selected):
        self.selected = bool(selected)
        self.refresh_style()

    def set_tint(self, color):
        self.tint = color
        self.refresh_style()

    def refresh_style(self):
        border = BORDER
        if self.role in ("nav", "open"):
            background = "#374351" if self.selected else HEADER
            hover = "#414f5e"
            border = "#63707f" if self.role == "open" else background
            foreground = SURFACE if self.active or self.selected else "#99a6b3"
        elif not self.active:
            background, hover, foreground = DISABLED, DISABLED, self.tint or DISABLED_INK
            border = "#e1e5e9"
        elif self.selected:
            background, hover, foreground = SOFT_ACCENT, "#ffe5d6", self.tint or ACCENT
            border = "#eeac90"
        elif self.role == "primary":
            background, hover, foreground = ACCENT, "#ad3815", SURFACE
            border = ACCENT
        elif self.role == "danger":
            background, hover, foreground = SURFACE, "#fff1f2", "#b23c51"
        else:
            background, hover, foreground = SURFACE, "#f0f3f6", self.tint or INK
        self.color, self.hovercolor = background, hover
        self.ax.set_facecolor(background)
        self.label.set_color(foreground)
        self.label.set_weight("bold" if self.selected or self.role == "primary" else "normal")
        self.ax.patch.set_edgecolor(border)
        if self.icon is not None:
            self.icon.set_edgecolor(foreground)


class ThemedTextBox(TextBox):
    def __init__(self, ax, label, initial="", **kwargs):
        kwargs.setdefault("color", SURFACE)
        kwargs.setdefault("hovercolor", "#fffaf7")
        super().__init__(ax, label, initial=initial, **kwargs)
        _control_surface(ax)
        for text in (self.label, self.text_disp):
            style_text(text)
            text.set_fontsize(INPUT_FONT_SIZE)
        self.label.set_color(MUTED)
        self.label.set_fontsize(LABEL_FONT_SIZE)
        self._style()

    def sync_value(self, value):
        """Refresh a model-owned value as part of the caller's next draw."""
        value = str(value)
        if self.text == value:
            return
        if self.capturekeystrokes:
            self.set_val(value)
        else:
            # TextBox.set_val draws the entire canvas to position the cursor.
            self.text_disp.set_text(value)
            self.cursor.set_visible(False)

    def stop_typing(self):
        if self.capturekeystrokes:
            super().stop_typing()
            self._style()
        elif self.cursor.get_visible():
            # Clicking elsewhere calls stop_typing on every idle text box.
            self.cursor.set_visible(False)
            self.ax.figure.canvas.draw_idle()

    def begin_typing(self):
        super().begin_typing()
        self.ax.patch.set_edgecolor(ACCENT)

    def set_active(self, active):
        super().set_active(active)
        if hasattr(self, "text_disp"):
            self._style()

    def _style(self):
        self.color = SURFACE if self.active else DISABLED
        self.hovercolor = "#fffaf7" if self.active else DISABLED
        self.ax.set_facecolor(self.color)
        self.text_disp.set_color(INK if self.active else DISABLED_INK)
        self.ax.patch.set_edgecolor(ACCENT if self.capturekeystrokes else BORDER)


class ThemedSlider(Slider):
    def __init__(self, *args, **kwargs):
        _slider_defaults(kwargs)
        kwargs.setdefault("initcolor", "none")
        super().__init__(*args, **kwargs)
        _style_slider_text(self)


class ThemedRangeSlider(RangeSlider):
    def __init__(self, *args, **kwargs):
        _slider_defaults(kwargs)
        super().__init__(*args, **kwargs)
        _style_slider_text(self)


def _slider_defaults(kwargs):
    kwargs.setdefault("color", ACCENT)
    kwargs.setdefault("track_color", "#dce1e7")
    kwargs.setdefault("handle_style", dict(facecolor=SURFACE, edgecolor=ACCENT, size=8, edgewidth=1.5))


def _style_slider_text(slider):
    # Thin the visual track while preserving the full mouse target.
    slider.track.set_y(.39)
    slider.track.set_height(.22)
    if isinstance(slider, RangeSlider):
        slider.poly.set_transform(Affine2D().scale(1, .44).translate(0, .28)
                                  + slider.ax.get_xaxis_transform())
    else:
        slider.poly.set_y(.39)
        slider.poly.set_height(.22)
    for text in (slider.label, slider.valtext):
        style_text(text)
        text.set_fontsize(INPUT_FONT_SIZE)
    slider.label.set_color(INK)
    slider.valtext.set_color(MUTED)


def _plot_type(axes, scale):
    axes.tick_params(labelsize=8 * scale, pad=3 * scale, length=3 * scale)
    for axis in (axes.xaxis, axes.yaxis):
        axis.label.set_fontsize(LABEL_FONT_SIZE * scale)
        axis.labelpad = 3 * scale
    axes.title.set_fontsize(9 * scale)
    for text in axes.texts:
        text.set_fontsize(9 * scale)
    legend = axes.get_legend()
    if legend is not None:
        for text in legend.get_texts():
            text.set_parse_math(False)
            text.set_fontsize(8 * scale)
            style_text(text)


def style_plot(axes, *, dark=False):
    axes.set_facecolor(CANVAS if dark else SURFACE)
    style_border(axes, "#414c59" if dark else BORDER)
    axes.tick_params(colors="#b7c2d0" if dark else MUTED, width=.65)
    for text in (axes.title, axes.xaxis.label, axes.yaxis.label,
                 *axes.get_xticklabels(), *axes.get_yticklabels(), *axes.texts):
        style_text(text)
    axes.title.set_color("#f1f4f8" if dark else INK)
    for label in (axes.xaxis.label, axes.yaxis.label):
        label.set_color("#c0cbd6" if dark else MUTED)
    # Analysis axes are cleared and rebuilt as new measurements arrive.
    _plot_type(axes, viewer_scale(axes.figure))


def viewer_scale(figure):
    """Scale in logical units. Matplotlib already converts points at the device DPI."""
    width, height = figure.get_size_inches()
    # On a short widescreen, use the extra horizontal space up to the point
    # where stacked labels would touch their neighbours.
    fit = min(width / 10, height / 8 + .25 * max(0, width / 10 - height / 8),
              height / 7.2)
    return max(.80, min(2.4, fit if fit <= 1 else 1 + .85 * (fit - 1)))


class ViewerTheme(Artist):
    """Lay out the local UI before the axes draw, including on headless canvases."""

    def __init__(self, figure):
        super().__init__()
        self.set_zorder(-10)
        self.set_in_layout(False)
        figure.add_artist(self)
        figure.set_facecolor(UI_BACKGROUND)
        self._scale = None
        self._fonts = []
        self._plots = ()
        self._handles = []
        self._icons = []
        self._controls = []
        self._checks = []
        self._export_message = None
        self._groups = {"process": [], "editor": [], "measure": [], "workspace": []}

        def panel(group, rect, fill=SURFACE):
            x, y, w, h = rect
            patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=.007",
                transform=figure.transFigure, facecolor=fill, edgecolor=fill,
                linewidth=.6, zorder=-5, clip_on=False)
            patch.set_in_layout(False)
            figure.add_artist(patch)
            self._groups[group].append(patch)

        def bar(x, y, w, h, color):
            return figure.add_artist(Rectangle((x, y), w, h, transform=figure.transFigure,
                                               facecolor=color, edgecolor="none", zorder=-4))

        bar(0, .936, 1, .064, HEADER)
        bar(0, .862, 1, .074, SURFACE)
        for i, (height, color) in enumerate(((.015, "#fa5d37"), (.028, "#ff8044"),
                                             (.036, "#ffac52"), (.021, "#ffd081"))):
            bar(.022 + .0065 * i, .968 - height / 2, .0043, height, color)
        figure.text(.056, .968, "FLIR SEQ Tool", fontsize=12, weight="bold", va="center", color=SURFACE)
        figure.add_artist(LineIcon("scale", (.03, .9075), figure.transFigure, ACCENT))
        figure.text(.045, .9075, "Scale", fontsize=9.5, weight="bold", va="center")

        panel("workspace", (.016, .187, .726, .665), CANVAS)
        panel("workspace", (.016, .009, .726, .167))
        panel("workspace", (.754, .009, .230, .843))
        self._summary_labels = figure.text(.770, .176, "Source size\nView size\nSelected",
                                           va="top", linespacing=1.7, fontsize=9, color=MUTED)
        self._summary_values = figure.text(.968, .176, "", va="top", ha="right",
                                           linespacing=1.7, fontsize=9)
        panel("measure", (.016, .488, .662, .364))
        panel("measure", (.69, .488, .294, .364))
        panel("measure", (.016, .205, .968, .218))
        panel("measure", (.016, .009, .968, .186))
        for group, headings in (
            ("process", ((.822, "Frame range"), (.612, "View & selection"), (.418, "Export"))),
            ("editor", ((.822, "Rotation"), (.537, "Crop area"))),
        ):
            for i, (y, label) in enumerate(headings):
                self._groups[group].append(figure.text(.770, y, label, fontsize=10.5,
                                                       weight="bold", va="center"))
                if i:
                    self._groups[group].append(bar(.770, y + .028, .198, .0014, "#e2e6ea"))
        self.show_page("process")

    def show_page(self, page, *, editing=False):
        for group, items in self._groups.items():
            visible = (group == "measure" if page == "measure"
                       else group in ("workspace", "editor" if editing else "process"))
            for artist in items:
                artist.set_visible(visible)

    def update_selection(self, transform, start, end):
        crop = transform.crop
        count = end - start + 1
        self._summary_values.set_text(
            f"{transform.source_width} × {transform.source_height} px\n"
            f"{crop.width} × {crop.height} px\n"
            f"{count:,} {'frame' if count == 1 else 'frames'}")

    def style_figure_text(self, figure, *, plots, sliders, export_message):
        self._export_message = export_message
        self._plots = plots
        # Capture design sizes once. Never multiply a previously resized font.
        labels = [*figure.texts, *(a for a in figure.artists if isinstance(a, Text))]
        for ax in figure.axes:
            if ax not in plots:
                labels.extend(ax.texts)
                self._checks.extend((item, item.get_sizes().copy()) for item in ax.collections
                                    if isinstance(item, PathCollection))
            if isinstance(ax.patch, FancyBboxPatch):
                self._controls.append(ax)
        for text in labels:
            style_text(text)
            self._fonts.append((text, text.get_fontsize()))
        self._icons = figure.findobj(LineIcon)
        self._handles = [line for slider in sliders for line in slider.ax.lines
                         if line.get_marker() == "o"]
        self._scale = None

    def draw(self, renderer):
        # Export confirmation and progress take precedence over the idle summary.
        summary = (self._export_message is not None and self._export_message.get_visible()
                   and not self._export_message.get_text())
        if summary != self._summary_labels.get_visible():
            self._summary_labels.set_visible(summary)
            self._summary_values.set_visible(summary)
        scale = viewer_scale(self.figure)
        size = tuple(self.figure.get_size_inches())
        if self._scale == (size, scale):
            return
        self._scale = (size, scale)
        for text, base in self._fonts:
            text.set_fontsize(base * scale)
        for ax in self._plots:
            _plot_type(ax, scale)
        for ax in self._controls:
            ratio = ax.bbox.height / max(1, ax.bbox.width)
            ax.patch.set_mutation_scale(ratio)
            ax.patch.set_mutation_aspect(1 / max(.01, ratio))
        for icon in self._icons:
            icon.scale = scale
        for handle in self._handles:
            handle.set_markersize(8 * scale)
            handle.set_markeredgewidth(1.5 * scale)
        for marker, areas in self._checks:
            marker.set_sizes(areas * scale ** 2)
        self.stale = False
