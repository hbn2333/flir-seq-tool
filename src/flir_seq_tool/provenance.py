"""Recorded contiguous parent spans; never infer an unrecorded original SEQ."""

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING

from .transform import FrameTransform

if TYPE_CHECKING:
    from .selection import SourceIdentity


@dataclass(frozen=True)
class SourceLink:
    source: 'SourceIdentity'
    start_frame: int
    frame_count: int
    transform: FrameTransform | None = None

    def __post_init__(self):
        from .selection import SourceIdentity
        if not isinstance(self.source, SourceIdentity):
            raise ValueError('provenance source must be a SourceIdentity')
        for value in (self.start_frame, self.frame_count):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError('provenance span must use integer frames')
        if self.start_frame < 0 or self.frame_count < 1 or self.start_frame + self.frame_count > self.source.num_frames:
            raise ValueError('provenance span exceeds parent source')
        if self.transform is not None:
            if not isinstance(self.transform, FrameTransform):
                raise ValueError('provenance transform must be a FrameTransform')
            if (self.transform.source_width, self.transform.source_height) != (self.source.width, self.source.height):
                raise ValueError('provenance transform source dimensions mismatch')

    def to_dict(self):
        from .selection import transform_to_dict
        payload = dict(source=self.source.to_dict(), start_frame=self.start_frame, frame_count=self.frame_count)
        if self.transform is not None:
            payload['transform'] = transform_to_dict(self.transform)
        return payload

    @classmethod
    def from_dict(cls, payload):
        from .selection import SourceIdentity, transform_from_dict
        keys = {'source', 'start_frame', 'frame_count'}
        if not isinstance(payload, dict) or set(payload) not in (keys, keys | {'transform'}):
            raise ValueError('provenance link keys mismatch')
        if not isinstance(payload['source'], dict):
            raise ValueError('provenance source must be an object')
        source = SourceIdentity.from_dict(payload['source'])
        transform = transform_from_dict(payload['transform'], source) if 'transform' in payload else None
        return cls(source, payload['start_frame'], payload['frame_count'], transform)


def validate_provenance(child, links):
    if not isinstance(links, tuple) or not all(isinstance(link, SourceLink) for link in links):
        raise ValueError('provenance must be a tuple of SourceLink records')
    current = child
    for link in links:
        if link.frame_count != current.num_frames:
            raise ValueError('provenance count does not describe the complete child')
        child_dimensions = (link.source.width, link.source.height)
        if link.transform is not None:
            child_dimensions = (link.transform.crop.width, link.transform.crop.height)
        if (current.width, current.height) != child_dimensions:
            raise ValueError('provenance child dimensions mismatch')
        current = link.source


def origin_fields(links, source_frame):
    if isinstance(source_frame, bool) or not isinstance(source_frame, int) or source_frame < 0:
        raise ValueError('source frame must be a nonnegative integer')
    if not isinstance(links, tuple) or not all(isinstance(link, SourceLink) for link in links):
        raise ValueError('provenance must be a tuple of SourceLink records')
    if not links:
        return dict(origin_source_identity_json=None, origin_frame=None,
                    origin_scope='unknown', origin_depth=0, origin_status='unknown')
    frame = source_frame
    for previous, link in zip((None, *links[:-1]), links):
        if previous is not None and previous.source.num_frames != link.frame_count:
            raise ValueError('provenance count does not describe the complete parent')
        if frame >= link.frame_count:
            raise ValueError('frame exceeds recorded provenance span')
        frame += link.start_frame
    return dict(origin_source_identity_json=json.dumps(links[-1].source.to_dict(), sort_keys=True,
                    separators=(',', ':'), allow_nan=False), origin_frame=frame,
                origin_scope='earliest_recorded_source', origin_depth=len(links), origin_status='recorded_chain')
