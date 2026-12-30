from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event

import matplotlib.pyplot as plt
import numpy as np

from flir_seq_tool import viewer
from flir_seq_tool.extraction import ExportProgress, ExportStatus
from flir_seq_tool.measurement_models import MeasurementSettings, Roi
from flir_seq_tool.models import ObjectParameterSnapshot, TemperatureFrame
from flir_seq_tool.transform import CropRect, FrameTransform


class ArrayReader:
    width, height, num_frames = 24, 18, 5
    object_parameters = ObjectParameterSnapshot(.95, 295, .5, 294, .5, 1.)

    def __init__(self, path):
        self.path = path
        path.write_bytes(b"source fixture")
        self.values = np.arange(self.width * self.height, dtype=np.float32).reshape(self.height, self.width)

    def timestamp_at(self, index):
        return datetime(2026, 1, 1) + timedelta(microseconds=37_123 * index)

    def temperature_frame_at(self, index):
        return TemperatureFrame(index, self.timestamp_at(index), self.values + index)


def make_session(tmp_path):
    reader = ArrayReader(tmp_path / "source.seq")
    session = viewer.ViewerSession(reader, vmin=10, vmax=150, colormap="magma")
    rotated = session.applied_transform.with_angle(5)
    session.apply_transform(replace(rotated, crop=CropRect(6, 6, 12, 8)))
    session.measurement.settings = MeasurementSettings(
        rois=(Roi("r1", "Test ROI", 1, 1, 5, 4, "#ffffff", True),), active_roi_id="r1",
    )
    session.timeline.set_pending(1, 3)
    return session


def test_export_reopens_the_applied_pixels_and_measurement_setup_without_the_source(tmp_path):
    from flir_seq_tool.reader import open_temperature_reader
    from flir_seq_tool.temperature_sequence_export import prepare_temperature_export, run_temperature_export

    original = make_session(tmp_path)
    target = tmp_path / "export.tseq"
    expected = [original.frame_at(index) for index in (1, 2, 3)]
    confirmation = prepare_temperature_export(original.reader.path, target, original.selection_document())
    result = run_temperature_export(confirmation.request, progress=ExportProgress(), cancel_event=Event(),
                                    reader_factory=lambda path: nullcontext(original.reader))
    assert result.status is ExportStatus.SUCCEEDED, result.message
    original.reader.path.unlink()
    assert list(tmp_path.iterdir()) == [target]

    with open_temperature_reader(target) as reader:
        restored = viewer.ViewerSession(reader)
        restored.restore_startup()
        assert (reader.width, reader.height, reader.num_frames) == (12, 8, 3)
        assert restored.applied_transform == FrameTransform.identity(12, 8)
        assert restored.measure_source_range() == (0, 2)
        assert restored.measurement.settings == original.measurement.settings
        assert restored.color_limits == original.color_limits
        assert restored.colormap == "magma"
        assert restored.provenance[0].start_frame == 1
        assert restored.provenance[0].transform == original.applied_transform
        for local in (2, 0, 1):
            actual = restored.frame_at_local(local)
            assert actual.timestamp == expected[local].timestamp
            np.testing.assert_array_equal(actual.temperature_c, expected[local].temperature_c)


def test_cancel_and_concurrent_target_change_preserve_existing_data(tmp_path):
    from flir_seq_tool.temperature_sequence_export import prepare_temperature_export, run_temperature_export

    session = make_session(tmp_path)
    target = tmp_path / "export.tseq"
    target.write_bytes(b"old")
    request = prepare_temperature_export(session.reader.path, target, session.selection_document()).request
    cancel = Event()
    cancel.set()
    factory = lambda path: nullcontext(session.reader)
    result = run_temperature_export(request, progress=ExportProgress(), cancel_event=cancel, reader_factory=factory)
    assert result.status is ExportStatus.CANCELLED
    assert target.read_bytes() == b"old"
    target.write_bytes(b"external replacement")
    result = run_temperature_export(request, progress=ExportProgress(), cancel_event=Event(), reader_factory=factory)
    assert result.status is ExportStatus.FAILED
    assert "changed after confirmation" in result.message
    assert target.read_bytes() == b"external replacement"
    assert set(tmp_path.iterdir()) == {target, session.reader.path}


def test_process_crop_export_confirms_the_visible_range_and_output_dimensions(tmp_path):
    from flir_seq_tool.selection_dialogs import SelectionDialogs
    from flir_seq_tool.temperature_sequence_export import TemperatureSequenceExportJob

    session = make_session(tmp_path)
    target = tmp_path / "export.tseq"
    dialogs = SelectionDialogs()
    dialogs.choose_temperature_sequence_export = lambda folder, name: target
    ui = viewer.build_viewer(session, clips_root=tmp_path, dialogs=dialogs,
        temperature_export_job_factory=lambda request: TemperatureSequenceExportJob(
            request, reader_factory=lambda path: nullcontext(session.reader)))
    try:
        button = ui.temperature_export_button
        button._observers.process("clicked", None)
        assert button.label.get_text() == "Confirm export"
        assert "12 × 8" in ui.message_details["export"]
        assert "[1, 3]" in ui.message_details["export"]
        assert not target.exists()
        button._observers.process("clicked", None)
        job = ui.export_state.job
        job.join(5)
        ui.poll_export()
        assert job.result.status is ExportStatus.SUCCEEDED, job.result.message
        assert target.exists()
        assert button.label.get_text() == "Export cropped data"
        assert ui.pages.busy is None
    finally:
        ui.dispose(wait=True)
        plt.close(ui.figure)
