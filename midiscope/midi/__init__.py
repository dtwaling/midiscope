"""Public re-exports of the MIDI data model and fail-closed SMF parser."""

from midiscope.midi.model import (
    NoteEvent,
    ParsedMidi,
    TempoMetaEvent,
    TempoSegment,
    TimeDivision,
    TimeSignatureEvent,
    TrackData,
)
from midiscope.midi.parser import MidiParseError, parse_midi_bytes, parse_midi_file, tick_to_seconds

__all__ = [
    "MidiParseError",
    "NoteEvent",
    "ParsedMidi",
    "TempoMetaEvent",
    "TempoSegment",
    "TimeDivision",
    "TimeSignatureEvent",
    "TrackData",
    "parse_midi_bytes",
    "parse_midi_file",
    "tick_to_seconds",
]
