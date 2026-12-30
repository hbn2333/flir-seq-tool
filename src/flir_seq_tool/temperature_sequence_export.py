"""Stream a viewer selection to a standalone, cropped temperature sequence."""

from dataclasses import dataclass, replace
import os
from pathlib import Path
import tempfile
import threading

from .extraction import ExportAbortHandle, ExportProgress, ExportResult, ExportStatus
from .file_safety import DEFAULT_RAW_ROOT, TargetSnapshot, assert_snapshot, validate_write_path
from .frame_transformer import FrameTransformer
from .reader import open_temperature_reader
from .selection import SelectionDocument, validate_source_identity
from .temperature_sequence import (
    TEMPERATURE_SEQUENCE_SUFFIX,
    TemperatureSequenceReader,
    write_temperature_sequence,
)


@dataclass(frozen=True)
class TemperatureExportRequest:
    source_path: Path
    target_path: Path
    document: SelectionDocument
    source_snapshot: TargetSnapshot
    target_snapshot: TargetSnapshot


@dataclass(frozen=True)
class TemperatureExportConfirmation:
    request: TemperatureExportRequest
    summary: str

    @property
    def signature(self) -> TemperatureExportRequest:
        return self.request


def prepare_temperature_export(
    source: Path, target: Path, document: SelectionDocument,
) -> TemperatureExportConfirmation:
    source = Path(source).resolve(strict=True)
    target = Path(target).absolute()
    if target.suffix.lower() != TEMPERATURE_SEQUENCE_SUFFIX:
        raise ValueError(f"Use a {TEMPERATURE_SEQUENCE_SUFFIX} filename")
    validate_write_path(target, source_path=source, raw_root=DEFAULT_RAW_ROOT)
    source_snapshot = TargetSnapshot.capture(source)
    identity = document.source
    if (source.name, source_snapshot.size_bytes, source_snapshot.modified_time_ns) != (
        identity.filename, identity.size_bytes, identity.modified_time_ns,
    ):
        raise ValueError("Source changed before export confirmation")
    target_snapshot = TargetSnapshot.capture(target)
    selection, crop = document.selection, document.transform.crop
    overwrite = "YES (OVERWRITE)" if target_snapshot.exists else "NO"
    summary = (
        f"Existing target: {overwrite}\n"
        f"Cropped temperature data: {crop.width} × {crop.height} px, {selection.frame_count} frames\n"
        f"Source frames: [{selection.source_start_frame}, {selection.source_end_frame}]\n"
        f"Target: {target}"
    )
    return TemperatureExportConfirmation(
        TemperatureExportRequest(source, target, document, source_snapshot, target_snapshot), summary,
    )


class _Cancelled(Exception):
    pass


def run_temperature_export(
    request: TemperatureExportRequest, *, progress: ExportProgress, cancel_event: threading.Event,
    reader_factory=open_temperature_reader, abort_handle: ExportAbortHandle | None = None,
) -> ExportResult:
    partial = None
    handle = abort_handle or ExportAbortHandle()
    source, target, document = request.source_path, request.target_path, request.document
    span = document.selection

    def check_cancel() -> None:
        if cancel_event.is_set():
            raise _Cancelled()

    def check_paths() -> None:
        validate_write_path(target, source_path=source, raw_root=DEFAULT_RAW_ROOT)
        assert_snapshot(source, request.source_snapshot)
        assert_snapshot(target, request.target_snapshot)

    progress.update(status=ExportStatus.RUNNING, current=0, total=span.frame_count,
                    message="Saving cropped temperatures")
    try:
        check_cancel()
        check_paths()
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".crop-", suffix=target.suffix,
                                         delete=False) as stream:
            partial = Path(stream.name)
        with reader_factory(source) as reader:
            identity = replace(
                document.source, width=reader.width, height=reader.height, num_frames=reader.num_frames,
                first_timestamp=reader.timestamp_at(0), last_timestamp=reader.timestamp_at(reader.num_frames - 1),
            )
            validate_source_identity(document.source, identity)
            transformer = FrameTransformer(document.transform)

            def frames():
                for local, index in enumerate(range(span.source_start_frame, span.source_end_frame + 1)):
                    check_cancel()
                    frame = reader.temperature_frame_at(index)
                    yield replace(frame, temperature_c=transformer.apply(frame.temperature_c))
                    progress.update(current=local + 1)

            write_temperature_sequence(partial, document, reader.object_parameters, frames())
        check_cancel()
        progress.update(message="Validating cropped data")
        with TemperatureSequenceReader(partial) as saved:
            saved.temperature_frame_at(0)
            if saved.num_frames > 1:
                saved.temperature_frame_at(saved.num_frames - 1)
        with partial.open("r+b") as stream:
            os.fsync(stream.fileno())
        check_paths()
        if not handle.begin_publish(cancel_event):
            raise _Cancelled()
        progress.update(cancel_allowed=False, message="Publishing file")
        os.replace(partial, target)
        partial = None
        status = ExportStatus.SUCCEEDED
        message = f"Cropped data exported: {target}"
    except _Cancelled:
        status = ExportStatus.CANCELLED
        message = "Cropped data export cancelled"
    except Exception as exc:
        status = ExportStatus.FAILED
        message = f"Cropped data export failed: {exc}"
    finally:
        if partial is not None:
            try:
                partial.unlink(missing_ok=True)
            except OSError as exc:
                message += f"\nTemporary file remains: {partial}: {exc}"
    progress.update(status=status, message=message, cancel_allowed=False)
    return ExportResult(status, target, message)


class TemperatureSequenceExportJob(threading.Thread):
    def __init__(self, request: TemperatureExportRequest, *, reader_factory=open_temperature_reader):
        super().__init__(name="cropped-temperature-export", daemon=False)
        self.request = request
        self.progress = ExportProgress()
        self.cancel_event = threading.Event()
        self.result: ExportResult | None = None
        self._reader_factory = reader_factory
        self._abort_handle = ExportAbortHandle()

    def run(self) -> None:
        self.result = run_temperature_export(
            self.request, progress=self.progress, cancel_event=self.cancel_event,
            reader_factory=self._reader_factory, abort_handle=self._abort_handle,
        )

    def cancel(self) -> bool:
        return self._abort_handle.request_cancel(self.cancel_event)
