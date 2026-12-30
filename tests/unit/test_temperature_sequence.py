from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from zipfile import ZipFile

import numpy as np
import pytest

from flir_seq_tool.measurement_models import MeasurementSettings, Roi
from flir_seq_tool.models import ObjectParameterSnapshot, TemperatureFrame
from flir_seq_tool.selection import DisplaySettings, SourceIdentity, build_selection_document
from flir_seq_tool.transform import CropRect, FrameTransform


@pytest.fixture
def selection_and_frames():
    first = datetime(2026, 11, 27, 14, 23, 30, 123456, tzinfo=timezone(timedelta(hours=8)))
    times = [first, first, first - timedelta(microseconds=2)]
    source = SourceIdentity("raw.seq", 1000, 100, 9, 6, 8, first, first)
    transform = replace(FrameTransform.identity(9, 6), crop=CropRect(1, 2, 4, 3))
    roi = Roi("roi", "Sample", 1, 1, 2, 2, "#1f77b4", True)
    document = build_selection_document(
        source=source,
        source_start_frame=3,
        source_end_frame=5,
        start_timestamp=times[0],
        end_timestamp=times[-1],
        display=DisplaySettings("inferno", 20, 35),
        transform=transform,
        measurement=MeasurementSettings((roi,), roi.id),
    )
    parameters = ObjectParameterSnapshot(0.95, 298.15, 0.5, 294.25, 0.2, 1.0)
    base = np.arange(12, dtype=np.float32).reshape(3, 4)
    base[2, 3] = np.nan
    frames = [TemperatureFrame(index, time, base + index)
              for index, time in enumerate(times, start=3)]
    return document, parameters, frames


def test_sequence_round_trip_keeps_cropped_pixels_timestamps_and_settings(tmp_path, selection_and_frames):
    from flir_seq_tool.temperature_sequence import TemperatureSequenceReader, write_temperature_sequence

    document, parameters, frames = selection_and_frames
    path = tmp_path / "standalone.tseq"
    write_temperature_sequence(path, document, parameters, iter(frames))
    assert list(tmp_path.iterdir()) == [path]

    with TemperatureSequenceReader(path) as reader:
        assert (reader.width, reader.height, reader.num_frames) == (4, 3, 3)
        assert reader.export_document == document
        assert reader.object_parameters == parameters
        assert list(reader.iter_timestamps()) == [frame.timestamp for frame in frames]
        for index in (2, 0, 1, 2):
            actual = reader.temperature_frame_at(index)
            assert actual.frame_index == index
            assert actual.timestamp == frames[index].timestamp
            assert actual.temperature_c.dtype == np.float32
            np.testing.assert_array_equal(actual.temperature_c, frames[index].temperature_c)
        with pytest.raises(IndexError, match="frame index"):
            reader.temperature_frame_at(-1)
        with pytest.raises(IndexError, match="frame index"):
            reader.timestamp_at(3)


@pytest.mark.parametrize("damage", ["missing_frame", "wrong_frame_bytes", "invalid_version"])
def test_sequence_open_validates_manifest_and_members(tmp_path, selection_and_frames, damage):
    from flir_seq_tool.temperature_sequence import TemperatureSequenceReader, write_temperature_sequence

    document, parameters, frames = selection_and_frames
    source = tmp_path / "valid.tseq"
    write_temperature_sequence(source, document, parameters, frames)
    path = tmp_path / "damaged.tseq"
    with ZipFile(source) as saved, ZipFile(path, "w") as damaged:
        for name in saved.namelist():
            content = saved.read(name)
            if name == "frames/1.f32":
                if damage == "missing_frame":
                    continue
                if damage == "wrong_frame_bytes":
                    content = content[:-1]
            if name == "manifest.json" and damage == "invalid_version":
                payload = json.loads(content)
                payload["version"] = 2
                content = json.dumps(payload).encode("utf-8")
            damaged.writestr(name, content)

    with pytest.raises(ValueError, match="temperature sequence"):
        with TemperatureSequenceReader(path):
            pytest.fail("damaged sequence was opened")
    path.unlink()


@pytest.mark.parametrize("damage", ["count", "order", "shape", "dtype", "timestamp"])
def test_writer_rejects_frames_that_disagree_with_export_selection(tmp_path, selection_and_frames, damage):
    from flir_seq_tool.temperature_sequence import write_temperature_sequence

    document, parameters, frames = selection_and_frames
    if damage == "count":
        frames.pop()
    elif damage == "order":
        frames[0], frames[1] = frames[1], frames[0]
    elif damage == "shape":
        frames[0] = replace(frames[0], temperature_c=frames[0].temperature_c[:, :2])
    elif damage == "dtype":
        frames[0] = replace(frames[0], temperature_c=frames[0].temperature_c.astype(np.float64))
    else:
        frames[0] = replace(frames[0], timestamp=frames[0].timestamp + timedelta(seconds=1))

    with pytest.raises(ValueError, match="frame|timestamp"):
        write_temperature_sequence(tmp_path / "invalid.tseq", document, parameters, frames)
