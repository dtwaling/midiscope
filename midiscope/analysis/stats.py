"""Summary statistics, with GM percussion excluded only from tonal metrics."""

from dataclasses import dataclass

from midiscope.midi.model import ParsedMidi, TimeSignatureEvent


@dataclass(frozen=True, slots=True)
class PitchRange:
    min_midi: int
    max_midi: int


@dataclass(frozen=True, slots=True)
class SummaryStats:
    track_count: int
    duration_sec: float
    total_note_count: int
    note_density: float
    pitch_range: PitchRange | None
    per_track_note_counts: tuple[int, ...]
    time_signatures: tuple[TimeSignatureEvent, ...]


def compute_stats(parsed: ParsedMidi) -> SummaryStats:
    pitches = [n.pitch for n in parsed.notes if n.channel != 9]
    return SummaryStats(
        len(parsed.tracks),
        parsed.duration_sec,
        len(parsed.notes),
        len(parsed.notes) / parsed.duration_sec if parsed.duration_sec > 0 else 0.0,
        PitchRange(min(pitches), max(pitches)) if pitches else None,
        tuple(len(t.notes) for t in parsed.tracks),
        parsed.time_signatures,
    )
