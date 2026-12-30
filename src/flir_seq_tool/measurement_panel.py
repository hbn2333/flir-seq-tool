"""A paged ROI editor with one active rectangle selector and no SEQ access."""

from dataclasses import replace
import textwrap
from uuid import uuid4

from matplotlib.lines import Line2D
from matplotlib.path import Path
from matplotlib.patches import Rectangle
from matplotlib.widgets import CheckButtons, RectangleSelector
from .viewer_theme import (ThemedButton as Button, ThemedTextBox as TextBox, style_plot,
                           ACCENT, BORDER, INK, MUTED, COMPACT_BUTTON_FONT_SIZE, LABEL_FONT_SIZE)

from .measurement_models import CurrentAnalysis, MeasurementSettings, Roi
from .height_models import HeightSettings
from .height_panel import HeightPanel
from .measurement_stats import histogram, profile, summarize
from .measurement_plots import draw_distribution, draw_frame_curves, draw_profile
from .pixel_geometry import rect_from_extents
from .viewer_layout import label_above, MEASURE_RESULT_RECT, MEASURE_CURVE_TEMP_RECT, MEASURE_CURVE_DELTA_RECT


COLORS = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
          "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf")


def replace_roi(settings: MeasurementSettings, updated: Roi) -> MeasurementSettings:
    if not any(roi.id == updated.id for roi in settings.rois):
        raise ValueError("unknown ROI")
    config = settings.height_for(updated.id).for_height(updated.height)
    heights = tuple(config if h.roi_id == updated.id else h for h in settings.height_settings)
    if not any(h.roi_id == updated.id for h in heights):
        heights += (config,)
    return replace(settings, rois=tuple(updated if roi.id == updated.id else roi for roi in settings.rois),
                   height_settings=heights)


class MeasurePanel:
    PAGE_SIZE = 4

    def __init__(self, figure, image_axes, state, on_geometry_change, on_display_change, dialogs):
        self.figure, self.image_axes, self.state = figure, image_axes, state
        self.on_geometry_change, self.on_display_change = on_geometry_change, on_display_change
        self.dialogs = dialogs
        self.visible = self.busy = self.adding = self.updating = False
        self.page_index = 0
        self._frame = None
        self._analysis_key = None
        self._plot_key = None
        self._curve_cursors = ()
        self.current_analysis = None
        self.result_axes = None
        self.delta_axes = None
        self.current_local_frame = 0
        self.frame_count = 1
        self.on_calculate = self.on_cancel = None
        self.on_save_setup = self.on_export = None
        self.can_calculate = lambda: True
        self.can_export = lambda: False
        self.can_export_kind = lambda kind: self.can_export()
        self.on_export_height = None
        self.can_export_height = lambda kind: False
        self.on_interaction_change = None
        self._reported_adding = False
        self._disposed = False
        self.resampled = False
        self.drag_pending = False
        self._drag_extents = None
        self._dragging = False
        self._drag_timer = figure.canvas.new_timer(interval=100)
        self._drag_timer.single_shot = True
        self._drag_timer.add_callback(self.flush_drag)
        self.patches = []
        self.control_axes, self.widgets, self.callback_ids = [], [], []

        def axes(rect):
            ax = figure.add_axes(rect)
            self.control_axes.append(ax)
            return ax

        self.page_text = figure.text(.705, .827, "", fontsize=10, va="center", weight="bold")
        self.previous_button = Button(axes((.840, .814, .062, .026)), "Prev")
        self.next_button = Button(axes((.908, .814, .059, .026)), "Next")
        self.empty_list = figure.text(.836, .753, "No regions yet", ha="center", va="center",
                                      fontsize=9, color=MUTED)
        self.row_buttons, self.row_checks = [], []
        for row in range(self.PAGE_SIZE):
            y = .782 - row * .028
            checkbox = self.checkbox(axes((.705, y, .024, .024)))
            button = Button(axes((.735, y, .232, .024)), "")
            button.label.set_parse_math(False)
            button.label.set_fontsize(COMPACT_BUTTON_FONT_SIZE)
            button.on_clicked(lambda event, row=row: self._select_row(row))
            checkbox.on_clicked(lambda label, row=row: self._check_row(row))
            self.row_buttons.append(button)
            self.row_checks.append(checkbox)
        self.add_button = Button(axes((.705, .661, .127, .029)), "Add ROI", role="primary")
        self.delete_button = Button(axes((.840, .661, .127, .029)), "Delete", role="danger")
        self.name_box = TextBox(axes((.756, .624, .211, .027)), "Name", initial="")
        self.name_box.label.set(x=-.24, ha="left", fontsize=LABEL_FONT_SIZE)
        self.name_box.text_disp.set_parse_math(False)
        self.name_box.text_disp.set_clip_on(True)
        self.name_box.text_disp.set_clip_path(self.name_box.ax.patch)
        self.geometry_boxes = {name: TextBox(axes((.705 + .0675 * i, .573, .0595, .026)), name, initial="")
                               for i, name in enumerate(("x", "y", "width", "height"))}
        for box in self.geometry_boxes.values():
            label_above(box)
            box.label.set_fontsize(LABEL_FONT_SIZE)
        self.error_text = figure.text(.705, .527, "", color="crimson", fontsize=8, va="top", parse_math=False)
        self.stats_text = figure.text(.705, .565, "", fontsize=8.5, va="top", color=MUTED)
        self.mean_text = figure.text(.036, .775, "", fontsize=21, va="center", weight="bold", color=INK)
        self.analysis_note = figure.text(.036, .614, "", fontsize=8.5, va="top", color=MUTED, parse_math=False)
        self.readouts = [figure.text(.036, .823, "Mean temperature", fontsize=9, color=MUTED, va="center"),
                         self.mean_text, self.analysis_note]
        self.range_values = []
        for name, y in (("Minimum", .718), ("Maximum", .682), ("Range", .646)):
            caption = figure.text(.036, y, name, fontsize=9, color=MUTED, va="center")
            value = figure.text(.199, y, "", fontsize=9.5, color=INK, weight="bold", ha="right", va="center")
            self.readouts.extend((caption, value))
            self.range_values.append(value)
        self.current_button = Button(axes((.08, .440, .12, .026)), "Current frame")
        self.curves_button = Button(axes((.21, .440, .12, .026)), "Frame curves")
        self.height_button = Button(axes((.34, .440, .145, .026)), "Height analysis")
        self.distribution_button = Button(axes((.51, .440, .11, .026)), "Distribution")
        self.profile_button = Button(axes((.63, .440, .095, .026)), "Profile")
        self.horizontal_button = Button(axes((.74, .440, .10, .026)), "Horizontal")
        self.vertical_button = Button(axes((.85, .440, .10, .026)), "Vertical")
        self.mean_button = Button(axes((.50, .440, .08, .026)), "Mean")
        self.min_button = Button(axes((.59, .440, .08, .026)), "Min")
        self.max_button = Button(axes((.68, .440, .08, .026)), "Max")
        self.calculate_button = Button(axes((.77, .440, .10, .026)), "Calculate", role="primary")
        self.cancel_button = Button(axes((.88, .440, .07, .026)), "Cancel")
        self.save_setup_button = Button(axes((.15, .16, .17, .027)), "Save setup")
        self.export_csv_button = Button(axes((.35, .16, .17, .027)), "Export CSV")
        self.export_png_button = Button(axes((.55, .16, .17, .027)), "Export PNG")
        self.output_controls = (self.save_setup_button, self.export_csv_button, self.export_png_button)
        self.save_setup_button.on_clicked(lambda event: self.on_save_setup() if self.on_save_setup else None)
        for button, kind in ((self.export_csv_button, "csv"), (self.export_png_button, "png")):
            button.on_clicked(lambda event, kind=kind: self.on_export(kind) if self.on_export else None)
        for button in (*self.output_controls, self.previous_button, self.next_button):
            button.label.set_fontsize(COMPACT_BUTTON_FONT_SIZE)
        self.curve_controls = (self.mean_button, self.min_button, self.max_button,
                               self.calculate_button, self.cancel_button)
        for button in self.curve_controls:
            button.label.set_fontsize(COMPACT_BUTTON_FONT_SIZE)
        for button, value in ((self.mean_button, "mean"), (self.min_button, "min"), (self.max_button, "max")):
            button.on_clicked(lambda event, value=value: self._set_view("curve_metric", value))
        self.calculate_button.on_clicked(lambda event: self.on_calculate() if self.on_calculate else None)
        self.cancel_button.on_clicked(lambda event: self.on_cancel() if self.on_cancel else None)
        self.analysis_controls = (self.current_button, self.curves_button, self.height_button, self.distribution_button,
                                  self.profile_button, self.horizontal_button, self.vertical_button)
        for button, field, value in (
            (self.current_button, "result_view", "current"), (self.curves_button, "result_view", "curves"),
            (self.height_button, "result_view", "height"),
            (self.distribution_button, "frame_view", "distribution"), (self.profile_button, "frame_view", "profile"),
            (self.horizontal_button, "profile_direction", "horizontal"), (self.vertical_button, "profile_direction", "vertical"),
        ):
            button.label.set_fontsize(COMPACT_BUTTON_FONT_SIZE)
            button.on_clicked(lambda event, field=field, value=value: self._set_view(field, value))
        self.widgets = [*self.row_buttons, *self.row_checks, self.previous_button, self.next_button,
                        self.add_button, self.delete_button, self.name_box, *self.geometry_boxes.values(),
                        *self.analysis_controls, *self.curve_controls, *self.output_controls]
        self.previous_button.on_clicked(lambda event: self._turn_page(-1))
        self.next_button.on_clicked(lambda event: self._turn_page(1))
        self.add_button.on_clicked(lambda event: self.begin_add())
        self.delete_button.on_clicked(lambda event: self.delete_selected())
        self.name_box.on_submit(self._rename)
        for box in self.geometry_boxes.values():
            box.on_submit(self._submit_geometry)

        # Run before RectangleSelector's press handler, so a toolbar mode cannot
        # start a rectangle even when it was activated since the last refresh.
        self.callback_ids.append(figure.canvas.mpl_connect("button_press_event", self._before_press))
        self.selector = RectangleSelector(image_axes, self._on_select, interactive=True, useblit=False,
                                          button=[1], minspanx=1, minspany=1, spancoords="pixels")
        self.callback_ids.append(figure.canvas.mpl_connect("button_release_event", self._after_release))
        self.callback_ids.append(figure.canvas.mpl_connect("motion_notify_event", self._on_motion))
        self.callback_ids.append(figure.canvas.mpl_connect("key_press_event", self._on_key))
        self.height_panel = HeightPanel(self)
        self.control_axes.extend(self.height_panel.control_axes)
        self.widgets.extend(self.height_panel.widgets)
        self._sync()

    @property
    def selected(self):
        return next((roi for roi in self.state.settings.rois if roi.id == self.state.settings.active_roi_id), None)

    @staticmethod
    def checkbox(ax, label=""):
        """Single centered check mark for compact lists and labelled options."""
        widget = CheckButtons(ax, [label], [False], frame_props=dict(s=100, edgecolor=BORDER),
                              check_props=dict(s=84, color=ACCENT, linewidth=0))
        ax.set_axis_off()
        widget.labels[0].set_fontsize(LABEL_FONT_SIZE)
        frame, check = ax.collections
        if not label:
            for marker in (frame, check):
                marker.set_offsets([(.5, .5)])
        check.set_paths([Path([(-.47, .00), (-.34, .13), (-.12, -.09), (.33, .36),
                               (.46, .23), (-.12, -.35), (-.47, .00)])])
        return widget

    def _can_edit(self):
        return self.visible and not self.busy

    def _bounds(self):
        return self.image_axes.images[0].get_array().shape[::-1]

    def _publish(self, settings, *, geometry=False, sync=True):
        settings.validate_bounds(*self._bounds())
        if settings.height_unit == 'mm' and any(r.checked and settings.height_for(r.id).mm_per_pixel is None
                                                for r in settings.rois):
            settings = replace(settings, height_unit='px')
        self.state.settings = settings
        (self.on_geometry_change if geometry else self.on_display_change)()
        if self._frame is not None:
            self.refresh_frame(self._frame)
        if sync:
            self._sync()

    def begin_add(self):
        if not self._can_edit():
            return
        self.adding = True
        self.error_text.set_text("Drag a rectangle; Esc cancels")
        self.selector.clear()
        self._sync_selector()
        self._sync_analysis_controls()
        self.figure.canvas.draw_idle()

    def select(self, roi_id):
        if not self._can_edit():
            return
        index = next((i for i, roi in enumerate(self.state.settings.rois) if roi.id == roi_id), None)
        if index is None:
            raise ValueError("unknown ROI")
        self.adding = False
        self.page_index = index // self.PAGE_SIZE
        self._publish(replace(self.state.settings, active_roi_id=roi_id))

    def set_checked(self, roi_id, checked):
        if not self._can_edit():
            return
        roi = next(roi for roi in self.state.settings.rois if roi.id == roi_id)
        self._publish(replace_roi(self.state.settings, replace(roi, checked=checked)))

    def _select_row(self, row):
        index = self.page_index * self.PAGE_SIZE + row
        if self._can_edit() and index < len(self.state.settings.rois):
            self.select(self.state.settings.rois[index].id)

    def _check_row(self, row):
        if self.updating or not self._can_edit():
            return
        index = self.page_index * self.PAGE_SIZE + row
        if index < len(self.state.settings.rois):
            self.set_checked(self.state.settings.rois[index].id, bool(self.row_checks[row].get_status()[0]))

    def _turn_page(self, delta):
        if self._can_edit():
            self.page_index = max(0, min(self.page_index + delta, (len(self.state.settings.rois) - 1) // self.PAGE_SIZE))
            if self.state.settings.result_view == "height":
                self._plot_key = None  # The legend follows the visible ROI list.
            self._sync()
            if self._curve_cursors:
                self._style_curves()
                style_plot(self.result_axes)
                self.figure.canvas.draw_idle()

    def _style_curves(self):
        """Share a single color key between the two short frame graphs."""
        ax, delta = self.result_axes, self.delta_axes
        ax.set_ylabel("Temp. (°C)")
        for chart, rect in ((ax, MEASURE_CURVE_TEMP_RECT), (delta, MEASURE_CURVE_DELTA_RECT)):
            x, y, width, height = rect
            chart.set_position((x, y, width - .16, height))
            if chart.get_legend() is not None:
                chart.get_legend().remove()
        rois = [roi for roi in self.state.settings.rois if roi.checked]
        if len(rois) > self.PAGE_SIZE:
            start = self.page_index * self.PAGE_SIZE
            rois = [roi for roi in self.state.settings.rois[start:start + self.PAGE_SIZE] if roi.checked]
        handles = [Line2D([], [], color=roi.color, label=" ".join(roi.name.split())[:14]) for roi in rois]
        if handles:
            legend = ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.02, 0),
                               frameon=False, fontsize=8, handlelength=1.6)
            for text in legend.get_texts():
                text.set_parse_math(False)

    def _rename(self, name):
        if self.updating or not self._can_edit() or self.selected is None:
            return
        try:
            self._publish(replace_roi(self.state.settings, replace(self.selected, name=name)))
            self.error_text.set_text("")
        except ValueError as exc:
            self._sync()
            self.error_text.set_text(textwrap.fill(str(exc)[:50], width=38))

    def _submit_geometry(self, text):
        if self.updating or not self._can_edit() or self.selected is None:
            return
        try:
            before = self.state.settings
            changes = {name: int(box.text.strip()) for name, box in self.geometry_boxes.items()}
            updated = replace(self.selected, **changes)
            if updated != self.selected:
                self._publish(replace_roi(self.state.settings, updated), geometry=True)
            self._geometry_notice(before)
        except ValueError as exc:
            self._sync()
            self.error_text.set_text(textwrap.fill(str(exc)[:50], width=38))

    def _geometry_notice(self, before):
        disabled = any(before.height_for(roi.id).zones_enabled and not self.state.settings.height_for(roi.id).zones_enabled
                       for roi in self.state.settings.rois if any(r.id == roi.id for r in before.rois))
        self.error_text.set_text('Height zones disabled: adjust cuts\nso every zone contains a row' if disabled else '')

    def delete_selected(self):
        if not self._can_edit() or self.selected is None:
            return
        selected = self.selected
        if not self.dialogs.confirm(f"Delete {selected.name}?"):
            return
        rois = self.state.settings.rois
        index = rois.index(selected)
        remaining = tuple(roi for roi in rois if roi.id != selected.id)
        active = remaining[min(index, len(remaining) - 1)].id if remaining else None
        self.adding = False
        self.page_index = min(index, max(0, len(remaining) - 1)) // self.PAGE_SIZE
        self._publish(replace(self.state.settings, rois=remaining, active_roi_id=active,
                              height_settings=tuple(h for h in self.state.settings.height_settings if h.roi_id != selected.id)),
                      geometry=True)

    def _before_press(self, event):
        self.selector.set_active(self._can_edit() and self.image_axes.get_navigate_mode() is None
                                 and (self.adding or self.selected is not None))
        self._dragging = self.selector.active and event.inaxes is self.image_axes and event.button == 1

    def _on_select(self, press, release):
        if not self._can_edit() or self.image_axes.get_navigate_mode() is not None:
            return
        x0, x1, y0, y1 = self.selector.extents
        p0, p1 = self.image_axes.transData.transform((x0, y0)), self.image_axes.transData.transform((x1, y1))
        if abs(p1[0] - p0[0]) <= self.selector.minspanx or abs(p1[1] - p0[1]) <= self.selector.minspany:
            return
        try:
            before = self.state.settings
            crop = rect_from_extents((x0, x1, y0, y1))
            if self.adding:
                number, names = 1, {roi.name for roi in self.state.settings.rois}
                while f"ROI {number}" in names:
                    number += 1
                roi = Roi(uuid4().hex, f"ROI {number}", crop.x, crop.y, crop.width, crop.height,
                          COLORS[len(self.state.settings.rois) % len(COLORS)], True)
                settings = replace(self.state.settings, rois=(*self.state.settings.rois, roi), active_roi_id=roi.id,
                                   height_settings=(*self.state.settings.height_settings, HeightSettings(roi.id)))
                settings.validate_bounds(*self._bounds())
                self.adding = False
                self.page_index = (len(settings.rois) - 1) // self.PAGE_SIZE
            elif self.selected is not None:
                roi = replace(self.selected, x=crop.x, y=crop.y, width=crop.width, height=crop.height)
                if roi == self.selected:
                    return
                settings = replace_roi(self.state.settings, roi)
            else:
                return
            self._publish(settings, geometry=True)
            self._geometry_notice(before)
        except ValueError as exc:
            self.error_text.set_text(textwrap.fill(str(exc)[:50], width=38))

    def _after_release(self, event):
        was_dragging = self._dragging
        self._dragging = False
        self._drag_timer.stop()
        self.drag_pending = False
        self._drag_extents = None
        if self.visible and not self.updating:
            if was_dragging:
                self._sync()
            else:
                self._sync_selector()
            if self._frame is not None:
                self.refresh_frame(self._frame)
            self.figure.canvas.draw_idle()

    def _on_motion(self, event):
        if not self._dragging or not self._can_edit() or self.adding or self.selected is None:
            return
        self._drag_extents = tuple(self.selector.extents)
        if not self.drag_pending:
            self.drag_pending = True
            self._drag_timer.start()

    def flush_drag(self):
        extents = self._drag_extents
        self._drag_extents = None
        self.drag_pending = False
        self._drag_timer.stop()
        if extents is None or not self._can_edit() or self.selected is None or self.adding:
            return
        try:
            rect = rect_from_extents(extents)
            roi = replace(self.selected, x=rect.x, y=rect.y, width=rect.width, height=rect.height)
            if roi != self.selected:
                before = self.state.settings
                self._publish(replace_roi(self.state.settings, roi), geometry=True, sync=False)
                self._geometry_notice(before)
        except ValueError as exc:
            self.error_text.set_text(str(exc)[:50])

    def clear_current_analysis(self):
        self._analysis_key = None
        self._plot_key = None
        self._curve_cursors = ()
        self.current_analysis = None
        self._frame = None

    def set_result_axes(self, axes, delta_axes=None):
        self.result_axes = axes
        self.delta_axes = delta_axes
        self._plot_key = None
        self._curve_cursors = ()

    def _set_view(self, field, value):
        if self._can_edit():
            self._publish(replace(self.state.settings, **{field: value}))

    def refresh_frame(self, frame):
        """Consume the viewer's transformed frame; never read the source reader."""
        self._frame = frame
        roi = self.selected
        key = None if roi is None else (frame.frame_index, id(frame.temperature_c), roi.id,
                                        roi.x, roi.y, roi.width, roi.height)
        if key != self._analysis_key or (roi is not None and self.current_analysis is None):
            self._analysis_key = key
            self.current_analysis = None if roi is None else CurrentAnalysis(
                frame.frame_index, roi.id, summarize(frame.temperature_c, roi),
                histogram(frame.temperature_c, roi), profile(frame.temperature_c, roi, "horizontal"),
                profile(frame.temperature_c, roi, "vertical"))
        self._render_analysis()

        if self.visible:
            self._sync_analysis_controls()

    def _render_analysis(self):
        if not self.visible or self.busy:
            return
        analysis = self.current_analysis
        if analysis is None:
            self.mean_text.set_text("—")
            for text in self.range_values:
                text.set_text("—")
            self.stats_text.set_text("Add an ROI to inspect temperatures" if not self.state.settings.rois
                                     else "Select an ROI to inspect temperatures")
            self.analysis_note.set_text("")
        else:
            stats = analysis.stats
            def number(value):
                return "N/A" if value is None else f"{value:.2f}"
            self.mean_text.set_text(f"{number(stats.mean_c)} °C")
            for text, value in zip(self.range_values, (stats.min_c, stats.max_c, stats.delta_c)):
                text.set_text(f"{number(value)} °C")
            self.stats_text.set_text(
                f"Mean {number(stats.mean_c)} °C    Std {number(stats.std_c)} °C (ddof=0)\n"
                f"Valid pixels {stats.valid_pixels}/{stats.total_pixels}"
                + (f" ({stats.total_pixels - stats.valid_pixels} excluded)" if stats.valid_pixels < stats.total_pixels else ""))
            name = " ".join(self.selected.name.split())
            name = name[:13] + "…" if len(name) > 14 else name
            self.analysis_note.set_text(name + ("\nResampled temperatures" if self.resampled
                                                else "\nCropped pixel coordinates"))
        settings = self.state.settings
        curves = settings.result_view == "curves"
        # The frame affects the curve cursors but not the series read from the store.
        frame_key = None if curves else (id(analysis), self.current_local_frame)
        plot_key = (settings, self.state.status, id(self.state.result_store), self.frame_count, frame_key)
        if self.result_axes is not None and plot_key != self._plot_key:
            self._plot_key = plot_key
            self._curve_cursors = ()
            ax = self.result_axes
            ax.set_position(MEASURE_CURVE_TEMP_RECT if curves else MEASURE_RESULT_RECT)
            if self.delta_axes is not None:
                self.delta_axes.set_visible(curves and self.visible)
                self.delta_axes.set_position(MEASURE_CURVE_DELTA_RECT)
            if curves:
                if self.state.status == "complete" and self.state.result_store is not None and self.delta_axes is not None:
                    self._curve_cursors = draw_frame_curves(
                        ax, self.delta_axes, self.state.result_store, settings, self.current_local_frame, self.frame_count)
                    self._style_curves()
                else:
                    messages = {"stale": "Inputs changed — Calculate again", "cancelled": "Cancelled — Calculate again",
                                "failed": "Analysis failed — Calculate again"}
                    for result_ax in (ax, self.delta_axes):
                        if result_ax is not None:
                            result_ax.clear()
                            result_ax.set_axis_off()
                            result_ax.text(.5, .5, messages.get(self.state.status, "Not calculated"),
                                           transform=result_ax.transAxes, ha="center", va="center")
            elif settings.result_view == 'height':
                self.height_panel.draw(ax, self.delta_axes, self._frame)
            elif analysis is None:
                ax.clear()
                ax.set_axis_off()
                ax.text(.5, .5, "Select or add an ROI", transform=ax.transAxes, ha="center", va="center")
            elif settings.frame_view == "distribution":
                draw_distribution(ax, analysis.histogram)
                for bar in ax.patches:
                    bar.set(facecolor=self.selected.color, edgecolor="white", linewidth=.4)
            else:
                draw_profile(ax, getattr(analysis, settings.profile_direction))
                for line in ax.lines:
                    line.set_color(self.selected.color)
            for result_ax in (ax, self.delta_axes):
                if result_ax is not None:
                    style_plot(result_ax)
        else:
            for cursor in self._curve_cursors:
                if cursor.get_xdata()[0] != self.current_local_frame:
                    cursor.set_xdata([self.current_local_frame] * 2)
        self.figure.canvas.draw_idle()

    def _sync_analysis_controls(self):
        settings = self.state.settings
        ready = self.visible and not self.busy and not self.adding
        self.save_setup_button.set_active(ready)
        height = settings.result_view == 'height'
        self.error_text.set_y(.565 if height else .527)
        self.stats_text.set_visible(self.visible and not height)
        self.export_csv_button.ax.set_visible(self.visible and not height)
        self.export_csv_button.set_active(ready and not height and self.can_export_kind("csv"))
        self.export_png_button.ax.set_visible(self.visible and not height)
        self.export_png_button.set_active(ready and not height and self.can_export_kind("png"))
        self.save_setup_button.ax.set_position((.09, .16, .13, .027) if height else (.15, .16, .17, .027))
        self.export_png_button.ax.set_position((.77, .16, .13, .027) if height else (.55, .16, .17, .027))
        if self.delta_axes is not None:
            self.delta_axes.set_visible(self.visible and (settings.result_view == "curves" or
                                                         height and settings.height_view == 'zones'))
        for button in self.analysis_controls:
            visible = self.visible
            if button in (self.distribution_button, self.profile_button):
                visible = visible and settings.result_view == "current"
            elif button in (self.horizontal_button, self.vertical_button):
                visible = visible and settings.result_view == "current" and settings.frame_view == "profile"
            button.ax.set_visible(visible)
            button.set_active(visible and not self.busy)
        for button, selected in ((self.current_button, settings.result_view == "current"),
                                  (self.curves_button, settings.result_view == "curves"),
                                  (self.height_button, height),
                                  (self.distribution_button, settings.frame_view == "distribution"),
                                  (self.profile_button, settings.frame_view == "profile"),
                                  (self.horizontal_button, settings.profile_direction == "horizontal"),
                                  (self.vertical_button, settings.profile_direction == "vertical")):
            button.set_selected(selected)
        for button in self.curve_controls:
            visible = self.visible and (settings.result_view == "curves" or height and
                                        button in (self.calculate_button, self.cancel_button))
            button.ax.set_visible(visible)
            button.set_active(visible and not self.busy)
        self.calculate_button.set_active(self.visible and settings.result_view in ("curves", 'height')
                                          and not self.busy and not self.adding and bool(settings.rois) and self.can_calculate())
        self.cancel_button.set_active(self.visible and settings.result_view in ("curves", 'height') and self.busy)
        for button, value in ((self.mean_button, "mean"), (self.min_button, "min"), (self.max_button, "max")):
            button.set_selected(settings.curve_metric == value)
        self.height_panel.sync()
        if self._reported_adding != self.adding:
            self._reported_adding = self.adding
            if self.on_interaction_change:
                self.on_interaction_change()

    def _on_key(self, event):
        if self._can_edit() and event.key == "escape" and self.adding:
            self.adding = False
            self.error_text.set_text("")
            self._sync_selector()
            self._sync_analysis_controls()
            self.figure.canvas.draw_idle()

    def _sync_selector(self):
        selected = self.selected
        if selected is not None and not self.adding:
            self.selector.extents = (selected.x - .5, selected.x + selected.width - .5,
                                     selected.y - .5, selected.y + selected.height - .5)
            self.selector.set_props(edgecolor=selected.color)
        active = self._can_edit() and self.image_axes.get_navigate_mode() is None
        self.selector.set_active(active and (self.adding or selected is not None))
        self.selector.set_visible(self.visible and not self.adding and selected is not None)

    def _sync(self):
        if not self.visible:
            for widget in self.widgets:
                widget.active = False
            self.selector.set_active(False)
            self.selector.set_visible(False)
            for patch in self.patches:
                patch.set_visible(False)
            self.height_panel.sync()
            return
        self.updating = True
        try:
            count = len(self.state.settings.rois)
            self.page_index = max(0, min(self.page_index, max(0, count - 1) // self.PAGE_SIZE))
            enabled = self._can_edit()
            self.empty_list.set_visible(not count)
            for i, (button, checkbox) in enumerate(zip(self.row_buttons, self.row_checks)):
                index = self.page_index * self.PAGE_SIZE + i
                exists = index < count
                button.ax.set_visible(exists)
                checkbox.ax.set_visible(exists)
                button.set_active(enabled and exists)
                checkbox.active = enabled and exists
                roi = self.state.settings.rois[index] if exists else None
                button.label.set_text(" ".join(roi.name.split()) if roi else "")
                button.set_tint(roi.color if roi else None)
                button.set_selected(roi is not None and roi.id == self.state.settings.active_roi_id)
                status = bool(roi and roi.checked)
                if checkbox.get_status()[0] != status:
                    checkbox.set_active(0)
                    checkbox.active = enabled and exists
            selected = self.selected
            name = selected.name if selected else ""
            self.name_box.sync_value(name)
            self.name_box.set_active(enabled and selected is not None)
            for name, box in self.geometry_boxes.items():
                value = str(getattr(selected, name)) if selected else ""
                box.sync_value(value)
                box.set_active(enabled and selected is not None)
            self.add_button.set_active(enabled)
            self.delete_button.set_active(enabled and selected is not None)
            self.previous_button.set_active(enabled and self.page_index > 0)
            self.next_button.set_active(enabled and (self.page_index + 1) * self.PAGE_SIZE < count)
            page = f"  ·  {self.page_index + 1}/{(count + self.PAGE_SIZE - 1) // self.PAGE_SIZE}" if count > self.PAGE_SIZE else ""
            self.page_text.set_text(f"Regions ({count}){page}")
            for patch in self.patches:
                patch.remove()
            self.patches = []
            for roi in self.state.settings.rois:
                patch = Rectangle((roi.x - .5, roi.y - .5), roi.width, roi.height,
                                  fill=False, edgecolor=roi.color, linewidth=1.5, visible=self.visible)
                self.image_axes.add_patch(patch)
                self.patches.append(patch)
            self._sync_selector()
            self._sync_analysis_controls()
            self._render_analysis()
        finally:
            self.updating = False
        self.figure.canvas.draw_idle()

    def set_visible(self, visible):
        self.visible = bool(visible)
        if not visible:
            self.adding = False
            self._drag_timer.stop()
            self.drag_pending = False
            self._drag_extents = None
            self._dragging = False
            for widget in self.widgets:
                if getattr(widget, 'capturekeystrokes', False):
                    widget.stop_typing()
                widget.active = False
            if self.figure.canvas.mouse_grabber in self.control_axes:
                self.figure.canvas.release_mouse(self.figure.canvas.mouse_grabber)
        for artist in (*self.control_axes, self.page_text, self.empty_list, self.error_text,
                       self.stats_text, *self.readouts):
            artist.set_visible(self.visible)
        self._sync()

    def set_busy(self, busy):
        if self.busy == bool(busy):
            return
        self.busy = bool(busy)
        if self.busy:
            self._drag_timer.stop()
            self.drag_pending = False
            self._drag_extents = None
            self._dragging = False
            for widget in self.widgets:
                if getattr(widget, 'capturekeystrokes', False):
                    widget.stop_typing()
        self._sync()

    def dispose(self):
        if self._disposed:
            return
        for widget in self.widgets:
            widget.eventson = False
        self.set_visible(False)
        self.height_panel.dispose()
        self._drag_timer.remove_callback(self.flush_drag)
        self.selector.disconnect_events()
        for widget in self.widgets:
            widget.disconnect_events()
        for cid in self.callback_ids:
            self.figure.canvas.mpl_disconnect(cid)
        self._disposed = True


def build_measure_panel(figure, image_axes, state, on_geometry_change, on_display_change, dialogs):
    return MeasurePanel(figure, image_axes, state, on_geometry_change, on_display_change, dialogs)
