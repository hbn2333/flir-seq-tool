"""Shared figure-coordinate regions for the two viewer modes."""

import textwrap

from matplotlib.text import Text
from matplotlib.widgets import TextBox
from matplotlib.transforms import Bbox


NAV_RECTS = {"process": (.200, .948, .105, .040), "measure": (.311, .948, .108, .040),
             "open": (.824, .948, .154, .040)}
MEASURE_IMAGE_RECT = (0.075, 0.62, 0.46, 0.19)
MEASURE_COLORBAR_RECT = (0.55, 0.62, 0.018, 0.19)
MEASURE_CURRENT_RECT = (.145, .526, .43, .025)
MEASURE_RESULT_RECT = (.09, .26, .82, .125)
MEASURE_CURVE_TEMP_RECT = (.09, .322, .82, .062)
MEASURE_CURVE_DELTA_RECT = (.09, .26, .82, .045)
PROCESS_IMAGE_RECT = (.075, .245, .577, .551)


def process_colorbar_locator(image_axes):
    """Follow the aspect-fitted image on every draw, including shape changes."""
    def locate(_axes, _renderer):
        # Compute the aspect fit even when queried before the image axes draw.
        image_axes.apply_aspect()
        box = image_axes.get_position()
        return Bbox.from_bounds(box.x1 + .012, box.y0, .014, box.height)
    return locate


def measure_image_locator(axes, _renderer):
    """Leave the left column of the measurement pane available for ROI readings."""
    pane = axes.get_position(original=True)
    return Bbox.from_extents(.26, pane.y0, pane.x1, pane.y1)


def measure_colorbar_locator(image_axes):
    def locate(_axes, renderer):
        image_axes.apply_aspect(measure_image_locator(image_axes, renderer))
        box = image_axes.get_position()
        x, _, width, _ = MEASURE_COLORBAR_RECT
        return Bbox.from_bounds(x, box.y0, width, box.height)
    return locate

# Shared controls; page integration positions the surrounding page regions.
COLOR_SCALE_RECTS = {
    "fixed": (.099, .89, .070, .035),
    "per_frame": (.175, .89, .085, .035),
    "minimum": (.323, .89, .16, .035),
    "maximum": (.550, .89, .16, .035),
    "apply": (.724, .89, .065, .035),
    "auto": (.796, .89, .092, .035),
    "cancel": (.895, .89, .083, .035),
}


NORMAL_RECTS = {
    "current": (.145, .140, .474, .025),
    "range": (.145, .103, .474, .025),
    "start": (.770, .748, .093, .035),
    "end": (.875, .748, .093, .035),
    "confirm": (.770, .699, .198, .037),
    "reset": (.770, .654, .198, .035),
    "edit": (.770, .550, .198, .035),
    "save": (.770, .505, .198, .035),
    "load": (.770, .460, .198, .035),
    "temperature_export": (.770, .356, .198, .035),
    "export": (.770, .311, .198, .035),
    "video": (.770, .266, .198, .035),
    "cancel": (.770, .221, .198, .035),
}
EDITOR_RECTS = {
    "angle_slider": (.773, .743, .135, .025),
    "angle_box": (.770, .679, .198, .035),
    "quick": tuple((x, y, .093, .035) for y in (.630, .585) for x in (.770, .875)),
    "crop": tuple((x, y, .093, .035) for y in (.459, .39) for x in (.770, .875)),
    "actions": tuple((.770, y, .198, .035) for y in (.34, .295, .25, .205)),
}
# All information is top-aligned: multi-line text grows into its own region.
TEXT_POSITIONS = {
    "color_scale": (.022, .884),
    "export": (.15, .235),
    "progress": (.15, .145),
    "editor_status": (.770, .184),
    "editor_error": (.770, .147),
    "transform": (.15, .125),
    "timeline": (.15, .102),
    "message": (.15, .052),
}
PROCESS_TEXT_POSITIONS = {
    "transform": (.035, .078), "timeline": (.035, .055),
    "message": (.770, .073), "progress": (.770, .107),
    "export": (.770, .207),
}


def label_above(box: TextBox) -> None:
    box.label.set_position((0.0, 1.12))
    box.label.set_horizontalalignment("left")
    box.label.set_verticalalignment("bottom")


def fit_message(text: str, *, max_chars: int, max_lines: int) -> str:
    if max_chars < 24 or max_lines < 1:
        raise ValueError("message area too small")
    lines = []
    for paragraph in text.splitlines() or [""]:
        lines.extend(textwrap.wrap(
            paragraph, width=max_chars, break_long_words=True,
            break_on_hyphens=False,
        ) or [""])
    if len(lines) <= max_lines:
        return "\n".join(lines)
    hint = "... [F1: details]"
    result = lines[:max_lines]
    result[-1] = result[-1][:max_chars - len(hint)] + hint
    return "\n".join(result)


class BoundedMessage(Text):
    """Fit at draw time, retaining the original message for details and resizing.

    Draw-time fitting uses the actual renderer (including DPI changes), without
    scheduling recursive draws or making callers manage truncated text.
    """

    def __init__(self, figure, key, details, *, max_lines, fontsize=8.5, color="black"):
        self.key = key
        self.details = details
        self.max_lines = max_lines
        self.right_edge = .95
        self._drawing = False
        super().__init__(
            *TEXT_POSITIONS[key], text="", fontsize=fontsize, color=color,
            verticalalignment="top", transform=figure.transFigure,
            figure=figure, parse_math=False,
        )
        figure.add_artist(self)

    def set_text(self, text):
        original = str(text) if text is not None else ""
        if not self._drawing:
            self.details[self.key] = original
        super().set_text(original)

    def draw(self, renderer):
        if not self.get_visible():
            return
        original = self.details[self.key]
        available = max(1, (self.right_edge - self.get_position()[0]) * self.figure.bbox.width)
        # A fixed upper bound also keeps fitting predictable for huge messages.
        max_chars = min(max(24, int(available / 3)), max(24, len(original)))
        while True:
            displayed = fit_message(original, max_chars=max_chars, max_lines=self.max_lines)
            width = max((renderer.get_text_width_height_descent(
                line, self.get_fontproperties(), ismath=False,
            )[0] for line in displayed.splitlines()), default=0)
            if width <= available or max_chars <= 24:
                break
            max_chars = max(24, min(max_chars - 1, int(max_chars * available / width)))
        # Bypass our set_text: fitted content must never replace the full details.
        super().set_text(displayed)
        self._drawing = True
        try:
            super().draw(renderer)
        finally:
            self._drawing = False
