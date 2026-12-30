"""Lossless, random-access storage of cropped Celsius temperature frames."""

from collections.abc import Iterable, Iterator
from dataclasses import asdict, fields
from datetime import datetime
import json
import math
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import numpy as np

from .models import ObjectParameterSnapshot, TemperatureFrame
from .selection import SelectionDocument
from .sequence_paths import TEMPERATURE_SEQUENCE_SUFFIX


_VERSION = 1
_MANIFEST = "manifest.json"
_DTYPE = np.dtype("<f4")
_UNITS = "Celsius"
_PARAMETER_NAMES = {field.name for field in fields(ObjectParameterSnapshot)}


def _frame_name(local_index: int) -> str:
    return f"frames/{local_index}.f32"


def _validate_timestamps(document: SelectionDocument, timestamps: tuple[datetime, ...]) -> None:
    selection = document.selection
    if len(timestamps) != selection.frame_count:
        raise ValueError("frame count does not match the export selection")
    if timestamps[0] != selection.start_timestamp or timestamps[-1] != selection.end_timestamp:
        raise ValueError("frame timestamps do not match the export selection endpoints")
    is_aware = selection.start_timestamp.utcoffset() is not None
    if any((time.utcoffset() is not None) != is_aware for time in timestamps):
        raise ValueError("frame timestamps must use matching timezone awareness")


def _encode_parameters(parameters: ObjectParameterSnapshot) -> dict[str, float | str]:
    # Represent non-finite SDK values explicitly, keeping the manifest valid JSON.
    return {name: number if math.isfinite(number) else str(number)
            for name, number in asdict(parameters).items()}


def _decode_parameters(payload: object) -> ObjectParameterSnapshot:
    if not isinstance(payload, dict) or set(payload) != _PARAMETER_NAMES:
        raise ValueError("object parameters are missing or incomplete")
    values = {}
    for name, value in payload.items():
        numeric = type(value) in (int, float) and math.isfinite(value)
        special = isinstance(value, str) and value in ("nan", "inf", "-inf")
        if not numeric and not special:
            raise ValueError(f"invalid object parameter: {name}")
        values[name] = float(value)
    return ObjectParameterSnapshot(**values)


def write_temperature_sequence(
    path: Path,
    document: SelectionDocument,
    object_parameters: ObjectParameterSnapshot,
    frames: Iterable[TemperatureFrame],
) -> None:
    """Write transformed frames to a caller-owned output file in source frame order."""
    timestamps = []
    selection = document.selection
    shape = document.transform.output_shape
    parameters = _encode_parameters(object_parameters)
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
        for local_index, frame in enumerate(frames):
            if local_index >= selection.frame_count:
                raise ValueError("too many frames for the export selection")
            if frame.frame_index != selection.source_start_frame + local_index:
                raise ValueError("frame index does not match the export selection order")
            if not isinstance(frame.timestamp, datetime):
                raise ValueError("frame timestamp must be a datetime")
            matrix = frame.temperature_c
            if matrix.shape != shape:
                raise ValueError("frame shape does not match the cropped dimensions")
            if matrix.dtype.kind != "f" or matrix.dtype.itemsize != _DTYPE.itemsize:
                raise ValueError("frame temperatures must be float32")
            archive.writestr(_frame_name(local_index), matrix.astype(_DTYPE, copy=False).tobytes(order="C"))
            timestamps.append(frame.timestamp)

        _validate_timestamps(document, tuple(timestamps))
        manifest = {
            "version": _VERSION,
            "dtype": _DTYPE.str,
            "temperature_unit": _UNITS,
            "export_document": document.to_dict(),
            "object_parameters": parameters,
            "timestamps": [time.isoformat() for time in timestamps],
        }
        archive.writestr(_MANIFEST, json.dumps(manifest, allow_nan=False, ensure_ascii=False).encode("utf-8"))


class TemperatureSequenceReader:
    """Read one cropped frame at a time without the source recording."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve(strict=True)
        if self.path.suffix.lower() != TEMPERATURE_SEQUENCE_SUFFIX:
            raise ValueError(f"expected a {TEMPERATURE_SEQUENCE_SUFFIX} file: {self.path}")
        self._archive: ZipFile | None = None

    def __enter__(self) -> "TemperatureSequenceReader":
        if self._archive is not None:
            raise RuntimeError("temperature sequence reader is already open")
        try:
            archive = ZipFile(self.path)
            try:
                document, parameters, timestamps = self._read_metadata(archive)
            except BaseException:
                archive.close()
                raise
        except (BadZipFile, KeyError, ValueError, TypeError, OverflowError, RuntimeError) as exc:
            raise ValueError(f"invalid temperature sequence {self.path.name}: {exc}") from exc
        self._document = document
        self._parameters = parameters
        self._timestamps = timestamps
        self._archive = archive
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if self._archive is not None:
            self._archive.close()
            self._archive = None

    @staticmethod
    def _read_metadata(archive: ZipFile) -> tuple[
        SelectionDocument, ObjectParameterSnapshot, tuple[datetime, ...]
    ]:
        payload = json.loads(archive.read(_MANIFEST))
        keys = {"version", "dtype", "temperature_unit", "export_document", "object_parameters", "timestamps"}
        if not isinstance(payload, dict) or set(payload) != keys:
            raise ValueError("unexpected manifest fields")
        if type(payload["version"]) is not int or payload["version"] != _VERSION:
            raise ValueError("unsupported format version")
        if payload["dtype"] != _DTYPE.str or payload["temperature_unit"] != _UNITS:
            raise ValueError("unsupported temperature encoding")
        document = SelectionDocument.from_dict(payload["export_document"])
        parameters = _decode_parameters(payload["object_parameters"])
        if not isinstance(payload["timestamps"], list):
            raise ValueError("timestamps must be a list")
        timestamps = tuple(datetime.fromisoformat(value) for value in payload["timestamps"])
        _validate_timestamps(document, timestamps)

        files = archive.infolist()
        members = {entry.filename: entry for entry in files}
        if len(members) != len(files) or len(members) != document.selection.frame_count + 1:
            raise ValueError("wrong number of archive entries or duplicate entries")
        height, width = document.transform.output_shape
        frame_bytes = height * width * _DTYPE.itemsize
        for local_index in range(document.selection.frame_count):
            entry = members.get(_frame_name(local_index))
            if entry is None or entry.file_size != frame_bytes:
                raise ValueError(f"missing or invalid data length for frame {local_index}")
        return document, parameters, timestamps

    def _require_open(self) -> ZipFile:
        if self._archive is None:
            raise RuntimeError("temperature sequence reader is not open")
        return self._archive

    @property
    def export_document(self) -> SelectionDocument:
        self._require_open()
        return self._document

    @property
    def width(self) -> int:
        return self.export_document.transform.crop.width

    @property
    def height(self) -> int:
        return self.export_document.transform.crop.height

    @property
    def num_frames(self) -> int:
        return self.export_document.selection.frame_count

    @property
    def object_parameters(self) -> ObjectParameterSnapshot:
        self._require_open()
        return self._parameters

    def timestamp_at(self, frame_index: int) -> datetime:
        if not 0 <= frame_index < self.num_frames:
            raise IndexError(f"frame index out of range: {frame_index}")
        return self._timestamps[frame_index]

    def iter_timestamps(self) -> Iterator[datetime]:
        self._require_open()
        return iter(self._timestamps)

    def temperature_frame_at(self, frame_index: int) -> TemperatureFrame:
        timestamp = self.timestamp_at(frame_index)
        archive = self._require_open()
        try:
            values = archive.read(_frame_name(frame_index))
        except (BadZipFile, RuntimeError) as exc:
            raise ValueError(f"invalid temperature sequence frame {frame_index}: {exc}") from exc
        expected_bytes = self.width * self.height * _DTYPE.itemsize
        if len(values) != expected_bytes:
            raise ValueError(f"invalid temperature sequence frame {frame_index}: data length mismatch")
        temperature = np.frombuffer(values, dtype=_DTYPE).reshape(self.height, self.width)
        return TemperatureFrame(frame_index, timestamp, temperature.astype(np.float32, copy=True))
