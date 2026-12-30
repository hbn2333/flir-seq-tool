import matplotlib
matplotlib.use('Agg', force=True)
import matplotlib.pyplot as plt
from matplotlib.backend_bases import CloseEvent, ResizeEvent
import pytest

from flir_seq_tool.viewer import ViewerSession, build_viewer
from test_viewer import FakeTemperatureReader, make_frames


def test_button_abbreviation_keeps_font_and_restores_text_after_resize():
    from flir_seq_tool.viewer_theme import ThemedButton
    figure = plt.figure(figsize=(3, 2))
    full = 'Long button label ' * 3
    button = ThemedButton(figure.add_axes((.1, .2, .8, .4)), full)
    try:
        font_size = button.label.get_fontsize()
        figure.canvas.draw()
        assert button.label.get_text().endswith('…')
        assert button.label.get_fontsize() == font_size
        figure.set_size_inches(16, 2)
        figure.canvas.draw()
        assert button.label.get_text() == full
        button.label.set_text('New label $literal$')
        figure.canvas.draw()
        assert button.label.get_text() == 'New label $literal$'
        assert not button.label.get_parse_math()
    finally:
        plt.close(figure)


def test_light_theme_is_local_and_page_changes_preserve_input_lifecycle():
    from flir_seq_tool.viewer_theme import UI_BACKGROUND
    defaults = dict(matplotlib.rcParams)
    ui = build_viewer(ViewerSession(FakeTemperatureReader(make_frames(5))))
    try:
        original = ui.image.get_array().copy()
        limits = ui.image.get_clim()
        assert ui.figure.get_facecolor() == matplotlib.colors.to_rgba(UI_BACKGROUND)
        assert ui.process_button.selected
        ui.pages.switch('measure')
        assert ui.measure_button.selected and not ui.process_button.selected
        assert not ui.confirm_button.active
        assert not ui.confirm_button.ax.get_visible()
        ui.pages.switch('process')
        assert ui.confirm_button.active
        ui.edit_transform_button._observers.process('clicked', None)
        assert not ui.confirm_button.active
        assert ui.transform_editor.apply_button.active
        ui.transform_editor.cancel_button._observers.process('clicked', None)
        assert ui.confirm_button.active
        assert ui.image.get_clim() == limits
        assert (ui.image.get_array() == original).all()
        assert dict(matplotlib.rcParams) == defaults
    finally:
        ui.figure.canvas.callbacks.process('close_event', CloseEvent('close_event', ui.figure.canvas))
        plt.close(ui.figure)


def test_type_scales_together_without_dpi_or_repeated_resize_drift(make_measure_ui):
    ui = make_measure_ui(defer_color_scan=True)
    labels = (ui.process_button.label, ui.confirm_button.label, ui.start_box.text_disp,
              ui.start_box.label, ui.slider.label, ui.status_text, ui.axes.xaxis.label,
              ui.measure_panel.mean_text)

    def render(width, height, dpi):
        ui.figure.set_size_inches(width, height)
        ui.figure.set_dpi(dpi)
        ui.figure.canvas.draw()
        renderer = ui.figure.canvas.get_renderer()
        for button in (ui.confirm_button, ui.temperature_export_button, ui.process_button):
            box = button.label.get_window_extent(renderer)
            assert button.ax.bbox.contains(box.x0, box.y0)
            assert button.ax.bbox.contains(box.x1, box.y1)
            assert not button.label.get_text().endswith('…')
        return [label.get_fontsize() for label in labels]

    base = render(10, 8, 100)
    assert render(10, 8, 200) == pytest.approx(base)
    large = render(19.2, 10.8, 100)
    ratio = large[0] / base[0]
    assert 1.2 < ratio < 1.6
    assert large == pytest.approx([size * ratio for size in base])
    assert render(12.8, 6.7, 150)[1] >= .9 * base[1]
    assert render(10, 8, 100) == pytest.approx(base)


def test_header_reserves_space_for_range_and_small_window_hint(make_measure_ui):
    from flir_seq_tool.viewer_theme import SourceLabel
    ui = make_measure_ui(defer_color_scan=True)
    title, = ui.figure.findobj(SourceLabel)
    title.name = 'W' * 34 + '.seq'
    for size in ((10, 8), (8, 6), (32, 14.4), (10, 8)):
        ui.figure.set_size_inches(*size)
        canvas = ui.figure.canvas
        canvas.callbacks.process('resize_event', ResizeEvent('resize_event', canvas))
        canvas.draw()
        assert ui.size_warning_text.get_visible() != title.get_visible()
        visible = title if title.get_visible() else ui.size_warning_text
        box = visible.get_window_extent(canvas.get_renderer())
        assert ui.measure_button.ax.bbox.x1 < box.x0 < box.x1 < ui.open_button.ax.bbox.x0
        if title.get_visible():
            assert title.get_text().endswith('Frames 0–4')
            assert ('…' in title.get_text()) == (size[0] == 10)


@pytest.mark.parametrize("ratio", [1, 1.5, 2])
def test_tk_startup_uses_logical_desktop_size(ratio):
    from types import SimpleNamespace
    from flir_seq_tool.viewer_window import _size_for_display
    figure = plt.figure()
    figure.canvas.manager.window = SimpleNamespace(
        winfo_fpixels=lambda unit: 96 * ratio, winfo_screenwidth=lambda: 1366 * ratio,
        winfo_screenheight=lambda: 768 * ratio)
    try:
        _size_for_display(figure)
        width, height = figure.canvas.get_width_height()
        assert 1200 < width < 1366
        assert 600 < height < 720
    finally:
        plt.close(figure)
