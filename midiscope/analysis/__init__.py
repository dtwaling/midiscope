"""Pure analysis orchestration over parsed MIDI events."""

from dataclasses import dataclass

from midiscope.analysis.chords import ChordSpan, detect_chords
from midiscope.analysis.key import KeyResult, detect_key
from midiscope.analysis.stats import SummaryStats, compute_stats
from midiscope.analysis.tempo import TempoResult, analyze_tempo
from midiscope.midi.model import ParsedMidi, TimeDivision


@dataclass(frozen=True, slots=True)
class AnalysisReport:
    source_path: str
    midi_format: int
    division: TimeDivision
    stats: SummaryStats
    key: KeyResult
    tempo: TempoResult
    chords: tuple[ChordSpan, ...]


def analyze_midi(parsed: ParsedMidi, source_path: str) -> AnalysisReport:
    tempo = analyze_tempo(parsed)
    return AnalysisReport(
        source_path,
        parsed.midi_format,
        parsed.division,
        compute_stats(parsed),
        detect_key(parsed),
        tempo,
        detect_chords(parsed, tempo),
    )
