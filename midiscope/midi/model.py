"""Immutable parsed-MIDI data model (docs/spec.md Section 3.1)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TimeDivision:
    is_smpte: bool
    ticks_per_quarter: int | None
    smpte_fps: float | None
    ticks_per_frame: int | None

    @property
    def ticks_per_second(self) -> float | None:
        if not self.is_smpte or self.smpte_fps is None or self.ticks_per_frame is None:
            return None
        return self.smpte_fps * self.ticks_per_frame


@dataclass(frozen=True, slots=True)
class NoteEvent:
    track_index: int
    channel: int
    pitch: int
    velocity: int
    start_tick: int
    end_tick: int
    start_sec: float
    end_sec: float


@dataclass(frozen=True, slots=True)
class TempoMetaEvent:
    tick: int
    track_index: int
    event_index: int
    us_per_quarter: int
    time_sec: float


@dataclass(frozen=True, slots=True)
class TempoSegment:
    start_tick: int
    start_sec: float
    us_per_quarter: int


@dataclass(frozen=True, slots=True)
class TimeSignatureEvent:
    tick: int
    track_index: int
    event_index: int
    numerator: int
    denominator: int
    time_sec: float


@dataclass(frozen=True, slots=True)
class TrackData:
    index: int
    name: str | None
    eot_tick: int
    notes: tuple[NoteEvent, ...]


@dataclass(frozen=True, slots=True)
class ParsedMidi:
    midi_format: int
    division: TimeDivision
    tracks: tuple[TrackData, ...]
    notes: tuple[NoteEvent, ...]
    tempo_events: tuple[TempoMetaEvent, ...]
    tempo_segments: tuple[TempoSegment, ...]
    time_signatures: tuple[TimeSignatureEvent, ...]
    max_tick: int
    duration_sec: float
