"""Unit tests for midiscope.midi (R1): data model, fail-closed parser, tick conversion."""

import struct
from pathlib import Path

import pytest

from midiscope.midi import (
    MidiParseError,
    TempoSegment,
    TimeDivision,
    parse_midi_bytes,
    parse_midi_file,
    tick_to_seconds,
)

VALID_FIXTURES = (
    "c_major_scale.mid",
    "a_minor_scale.mid",
    "c_major_chords.mid",
    "triad_progression.mid",
    "tempo_changes_multitrack.mid",
    "estimated_tempo_no_meta.mid",
    "zero_note_valid.mid",
    "drums_only_ch10.mid",
    "smpte_25fps.mid",
)

CORRUPT_FIXTURES = (
    "corrupt_bad_magic.mid",
    "corrupt_truncated_mtrk.mid",
    "corrupt_running_status_after_meta.mid",
    "corrupt_missing_eot.mid",
    "corrupt_format2.mid",
    "corrupt_vlq_overflow.mid",
)

PPQ = TimeDivision(False, 480, None, None)
SMPTE_25 = TimeDivision(True, None, 25.0, 40)
ONE_TEMPO = (TempoSegment(0, 0.0, 500_000),)


def load(fixtures_dir: Path, name: str) -> bytes:
    return (fixtures_dir / name).read_bytes()


def build(division: int = 480, tracks: bytes = b"", midi_format: int = 0, ntrks: int = 1) -> bytes:
    return struct.pack(">4sIHHH", b"MThd", 6, midi_format, ntrks, division) + tracks


def mtrk(payload: bytes) -> bytes:
    return struct.pack(">4sI", b"MTrk", len(payload)) + payload


def eot(delta: int = 0) -> bytes:
    return bytes([delta, 0xFF, 0x2F, 0x00])


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------


def test_time_division_helpers():
    assert PPQ.ticks_per_second is None
    assert SMPTE_25.ticks_per_second == 1000.0


def test_time_division_equality():
    assert PPQ == TimeDivision(False, 480, None, None)
    assert PPQ != SMPTE_25


# ---------------------------------------------------------------------------
# Valid fixtures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", VALID_FIXTURES)
def test_valid_fixtures_parse(fixtures_dir, name):
    parsed = parse_midi_file(fixtures_dir / name)
    assert parsed.midi_format in (0, 1)
    assert len(parsed.tracks) >= 1
    assert parsed.tempo_segments[0].start_tick == 0
    assert parsed.tempo_segments[0].start_sec == 0.0
    assert parsed.max_tick == max(t.eot_tick for t in parsed.tracks)
    for note in parsed.notes:
        assert note.start_tick <= note.end_tick
        assert 0 <= note.start_sec <= note.end_sec
        assert 1 <= note.velocity <= 127
        assert 0 <= note.channel <= 15


def test_c_major_scale(fixtures_dir):
    parsed = parse_midi_bytes(load(fixtures_dir, "c_major_scale.mid"))
    assert parsed.midi_format == 1
    assert parsed.division == PPQ
    assert len(parsed.tracks) == 2
    assert parsed.tracks[0].name == "Conductor"
    assert parsed.tracks[0].notes == ()
    assert parsed.tracks[0].eot_tick == 0
    assert parsed.tracks[1].eot_tick == 3840
    assert parsed.max_tick == 3840
    assert parsed.duration_sec == pytest.approx(4.0)
    pitches = [n.pitch for n in parsed.notes]
    assert pitches == [60, 62, 64, 65, 67, 69, 71, 72]
    assert [n.start_tick for n in parsed.notes] == [480 * i for i in range(8)]
    assert [n.end_tick for n in parsed.notes] == [480 * (i + 1) for i in range(8)]
    assert [n.start_sec for n in parsed.notes] == pytest.approx([0.5 * i for i in range(8)])
    assert all(n.channel == 0 and n.velocity == 96 for n in parsed.notes)
    assert all(n.track_index == 1 for n in parsed.notes)
    assert parsed.tempo_events[0].us_per_quarter == 500_000
    assert parsed.tempo_events[0].tick == 0
    assert parsed.tempo_segments == ONE_TEMPO
    assert len(parsed.time_signatures) == 1
    ts = parsed.time_signatures[0]
    assert (ts.tick, ts.numerator, ts.denominator, ts.time_sec) == (0, 4, 4, 0.0)


def test_c_major_scale_uses_running_status_bytes(fixtures_dir):
    data = load(fixtures_dir, "c_major_scale.mid")
    # Track 1 begins with one explicit 0x90 followed by status-less data bytes only.
    assert b"\x00\x90\x3c\x60\x83\x60\x3c\x00" in data
    assert b"\x80" not in data.split(b"MTrk", 2)[2]


def test_a_minor_scale(fixtures_dir):
    parsed = parse_midi_bytes(load(fixtures_dir, "a_minor_scale.mid"))
    assert parsed.midi_format == 0
    assert len(parsed.tracks) == 1
    assert [n.pitch for n in parsed.notes] == [69, 71, 72, 74, 76, 77, 79, 81]
    assert parsed.duration_sec == pytest.approx(4.0)
    assert parsed.tracks[0].name is None


def test_block_chord_fixtures(fixtures_dir):
    chords = parse_midi_bytes(load(fixtures_dir, "c_major_chords.mid"))
    assert len(chords.notes) == 12
    assert len(chords.tracks[0].notes) == 12
    assert chords.duration_sec == pytest.approx(2.0)
    assert {n.pitch for n in chords.notes} == {60, 64, 67}
    assert [n.start_sec for n in chords.tracks[0].notes[9:]] == pytest.approx([1.5, 1.5, 1.5])

    triads = parse_midi_bytes(load(fixtures_dir, "triad_progression.mid"))
    assert len(triads.notes) == 12
    assert triads.duration_sec == pytest.approx(4.0)
    # Notes are sorted globally by (start_tick, track_index, attack order).
    assert [n.pitch for n in triads.notes[3:6]] == [57, 60, 64]
    assert triads.notes[11].end_sec == pytest.approx(4.0)


def test_tempo_changes_multitrack(fixtures_dir):
    parsed = parse_midi_bytes(load(fixtures_dir, "tempo_changes_multitrack.mid"))
    assert parsed.midi_format == 1
    assert len(parsed.tracks) == 3
    assert [len(t.notes) for t in parsed.tracks] == [0, 4, 6]
    assert len(parsed.notes) == 10
    assert parsed.max_tick == 2880
    assert parsed.duration_sec == pytest.approx(2.5)
    # Same-tick duplicate collapses; consecutive identical value is dropped.
    assert [(e.tick, e.us_per_quarter) for e in parsed.tempo_events] == [
        (0, 500_000),
        (960, 250_000),
        (1920, 500_000),
    ]
    # The same-tick duplicate at tick 0 collapses to the last event in merge order.
    assert [e.track_index for e in parsed.tempo_events] == [1, 0, 1]
    assert [e.time_sec for e in parsed.tempo_events] == pytest.approx([0.0, 1.0, 1.5])
    assert [(s.start_tick, s.start_sec, s.us_per_quarter) for s in parsed.tempo_segments] == [
        (0, 0.0, 500_000),
        (960, 1.0, 250_000),
        (1920, 1.5, 500_000),
    ]
    by_pitch = {(n.track_index, n.pitch): n for n in parsed.notes}
    assert by_pitch[(1, 72)].start_sec == pytest.approx(1.5)
    assert by_pitch[(1, 72)].end_sec == pytest.approx(2.5)
    assert all(n.channel == 9 for n in parsed.tracks[2].notes)
    assert [n.pitch for n in parsed.tracks[2].notes] == [36, 42, 36, 42, 36, 42]
    assert len(parsed.time_signatures) == 1


def test_estimated_tempo_no_meta(fixtures_dir):
    parsed = parse_midi_bytes(load(fixtures_dir, "estimated_tempo_no_meta.mid"))
    assert parsed.tempo_events == ()
    assert parsed.tempo_segments == ONE_TEMPO
    assert len(parsed.notes) == 48
    assert parsed.duration_sec == pytest.approx(10.0)
    assert parsed.notes[3].start_sec == pytest.approx(0.625)


def test_zero_note_valid(fixtures_dir):
    parsed = parse_midi_bytes(load(fixtures_dir, "zero_note_valid.mid"))
    assert parsed.notes == ()
    assert parsed.tracks[0].name == "Empty"
    assert parsed.max_tick == 0
    assert parsed.duration_sec == 0.0
    assert parsed.tempo_segments == ONE_TEMPO
    assert parsed.time_signatures == ()


def test_drums_only_ch10(fixtures_dir):
    parsed = parse_midi_bytes(load(fixtures_dir, "drums_only_ch10.mid"))
    assert [n.pitch for n in parsed.notes] == [36, 38, 42, 38]
    assert all(n.channel == 9 and n.velocity == 100 for n in parsed.notes)
    assert parsed.duration_sec == pytest.approx(2.0)


def test_smpte_fixture(fixtures_dir):
    data = load(fixtures_dir, "smpte_25fps.mid")
    assert b"XINF" in data
    parsed = parse_midi_bytes(data)
    assert parsed.division == SMPTE_25
    assert parsed.duration_sec == pytest.approx(1.0)
    assert parsed.max_tick == 1000
    assert parsed.tempo_segments == ONE_TEMPO
    # Unclosed Note Ons are closed at the End-of-Track tick in FIFO order.
    assert [n.pitch for n in parsed.notes] == [60, 64, 67]
    assert [n.start_sec for n in parsed.notes] == pytest.approx([0.0, 0.0, 0.0])
    assert [n.end_sec for n in parsed.notes] == pytest.approx([1.0, 1.0, 1.0])
    assert parsed.notes[0].velocity == 100


# ---------------------------------------------------------------------------
# Corrupt fixtures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", CORRUPT_FIXTURES)
def test_corrupt_fixtures_fail_closed(fixtures_dir, name):
    with pytest.raises(MidiParseError):
        parse_midi_file(fixtures_dir / name)
    with pytest.raises(ValueError):
        parse_midi_bytes(load(fixtures_dir, name))


def test_corrupt_error_messages(fixtures_dir):
    expectations = {
        "corrupt_bad_magic.mid": "expected MThd magic",
        "corrupt_truncated_mtrk.mid": "Truncated chunk payload",
        "corrupt_running_status_after_meta.mid": "without active running status",
        "corrupt_missing_eot.mid": "Missing End-of-Track",
        "corrupt_format2.mid": "Unsupported SMF format",
        "corrupt_vlq_overflow.mid": "exceeds 4-byte",
    }
    for name, fragment in expectations.items():
        with pytest.raises(MidiParseError, match=fragment):
            parse_midi_bytes(load(fixtures_dir, name))


# ---------------------------------------------------------------------------
# Header-level edge cases
# ---------------------------------------------------------------------------


def test_zero_byte_input_rejected():
    with pytest.raises(MidiParseError):
        parse_midi_bytes(b"")


def test_riff_header_rejected():
    data = b"RIFF" + struct.pack(">I", 20) + b"RMID" + b"\x00" * 12
    with pytest.raises(MidiParseError, match="RIFF-wrapped RMID"):
        parse_midi_bytes(data)


def test_truncated_header_rejected():
    with pytest.raises(MidiParseError):
        parse_midi_bytes(b"MThd\x00\x00\x00\x06\x00")
    with pytest.raises(MidiParseError):
        parse_midi_bytes(struct.pack(">4sI", b"MThd", 100) + b"\x00" * 6)


def test_zero_ppq_rejected():
    with pytest.raises(MidiParseError, match="zero ticks per quarter"):
        parse_midi_bytes(build(0) + mtrk(eot()))


@pytest.mark.parametrize("fps", [0xE5, 0xE4, 0xE9, 0xEA])
def test_invalid_smpte_fps_rejected(fps):
    data = build(fps << 8 | 40) + mtrk(eot())
    with pytest.raises(MidiParseError, match="SMPTE frame rate"):
        parse_midi_bytes(data)


def test_zero_ticks_per_frame_rejected():
    with pytest.raises(MidiParseError, match="zero ticks per frame"):
        parse_midi_bytes(build(0xE700) + mtrk(eot()))


@pytest.mark.parametrize(
    "raw_div, expected",
    [
        (0xE728, (25.0, 40)),
        (0xE828, (24.0, 40)),
        (0xE328, (29.97, 40)),
        (0xE228, (30.0, 40)),
    ],
)
def test_smpte_frame_rates_decode(raw_div, expected):
    parsed = parse_midi_bytes(build(raw_div) + mtrk(eot()))
    fps, tpf = expected
    assert parsed.division == TimeDivision(True, None, fps, tpf)


def test_extended_mthd_length_is_accepted():
    extra = struct.pack(">4sI", b"MThd", 8) + struct.pack(">HHH", 0, 1, 480) + b"\x00\x00"
    parsed = parse_midi_bytes(extra + mtrk(eot()))
    assert parsed.midi_format == 0


@pytest.mark.parametrize("fmt", [2, 3, 7])
def test_unsupported_format_rejected(fmt):
    with pytest.raises(MidiParseError, match="Unsupported SMF format"):
        parse_midi_bytes(build(midi_format=fmt) + mtrk(eot()))


def test_format_zero_requires_single_track():
    with pytest.raises(MidiParseError, match="format 0"):
        parse_midi_bytes(build(ntrks=2) + mtrk(eot()) + mtrk(eot()))


def test_zero_track_count_rejected():
    with pytest.raises(MidiParseError):
        parse_midi_bytes(build(ntrks=0))


def test_duplicate_mthd_rejected():
    data = build() + mtrk(eot()) + struct.pack(">4sI", b"MThd", 6) + b"\x00" * 6
    with pytest.raises(MidiParseError, match="duplicate MThd"):
        parse_midi_bytes(data)


def test_extra_mtrk_rejected():
    with pytest.raises(MidiParseError, match="Extra MTrk"):
        parse_midi_bytes(build() + mtrk(eot()) + mtrk(eot()))


def test_missing_mtrk_rejected():
    with pytest.raises(MidiParseError, match="Track count mismatch"):
        parse_midi_bytes(build())


def test_truncated_chunk_header_rejected():
    with pytest.raises(MidiParseError, match="Truncated chunk header"):
        parse_midi_bytes(build() + b"MTrk\x00\x00")


def test_alien_chunks_are_skipped():
    alien = struct.pack(">4sI", b"ABCD", 4) + b"\x01\x02\x03\x04"
    parsed = parse_midi_bytes(build() + alien + mtrk(eot()) + alien)
    assert len(parsed.tracks) == 1


# ---------------------------------------------------------------------------
# Track-level edge cases
# ---------------------------------------------------------------------------


def test_trailing_bytes_after_eot_rejected():
    with pytest.raises(MidiParseError, match="Trailing bytes"):
        parse_midi_bytes(build() + mtrk(eot() + b"\x00"))


def test_empty_track_rejected():
    with pytest.raises(MidiParseError, match="Missing End-of-Track"):
        parse_midi_bytes(build() + mtrk(b""))


def test_nonzero_eot_length_rejected():
    with pytest.raises(MidiParseError, match="zero length"):
        parse_midi_bytes(build() + mtrk(bytes([0, 0xFF, 0x2F, 0x01, 0x00])))


def test_zero_microsecond_tempo_rejected():
    payload = bytes([0, 0xFF, 0x51, 0x03, 0x00, 0x00, 0x00]) + eot()
    with pytest.raises(MidiParseError, match="greater than zero"):
        parse_midi_bytes(build() + mtrk(payload))


def test_bad_tempo_length_rejected():
    payload = bytes([0, 0xFF, 0x51, 0x02, 0x07, 0xA1]) + eot()
    with pytest.raises(MidiParseError, match="length 3"):
        parse_midi_bytes(build() + mtrk(payload))


def test_bad_time_signature_rejected():
    with pytest.raises(MidiParseError, match="numerator"):
        parse_midi_bytes(build() + mtrk(bytes([0, 0xFF, 0x58, 0x04, 0, 2, 24, 8]) + eot()))
    with pytest.raises(MidiParseError, match="denominator"):
        parse_midi_bytes(build() + mtrk(bytes([0, 0xFF, 0x58, 0x04, 4, 31, 24, 8]) + eot()))


def test_unescaped_f8_rejected():
    payload = bytes([0, 0xF8, 0]) + eot()
    with pytest.raises(MidiParseError, match="0xF8"):
        parse_midi_bytes(build() + mtrk(payload))


@pytest.mark.parametrize("status", [0xF1, 0xF3, 0xF6, 0xFA, 0xFE])
def test_unescaped_system_status_rejected(status):
    with pytest.raises(MidiParseError, match="Illegal unescaped"):
        parse_midi_bytes(build() + mtrk(bytes([0, status]) + eot()))


def test_running_status_after_sysex_rejected():
    sysex = bytes([0, 0xF0, 0x02, 0x7E, 0xF7])
    with pytest.raises(MidiParseError, match="without active running status"):
        parse_midi_bytes(
            build() + mtrk(bytes([0, 0x90, 60, 64]) + sysex + bytes([0, 60, 0]) + eot())
        )


def test_running_status_decoding():
    # One explicit Note On, then status-less pairs; velocity 0 acts as Note Off.
    payload = bytes([0, 0x90, 60, 70, 10, 62, 80, 5, 60, 0, 5, 62, 0]) + eot()
    parsed = parse_midi_bytes(build() + mtrk(payload))
    assert [(n.pitch, n.start_tick, n.end_tick, n.velocity) for n in parsed.notes] == [
        (60, 0, 15, 70),
        (62, 10, 20, 80),
    ]


def test_running_program_change_uses_one_data_byte():
    payload = bytes([0, 0xC0, 5, 0, 6, 0, 0x90, 60, 64]) + eot(10)
    parsed = parse_midi_bytes(build() + mtrk(payload))
    assert parsed.notes[0].end_tick == 10


def test_data_byte_high_bit_rejected():
    with pytest.raises(MidiParseError):
        parse_midi_bytes(build() + mtrk(bytes([0, 0x90, 60, 0x80]) + eot()))


def test_truncated_vlq_rejected():
    with pytest.raises(MidiParseError, match="Truncated variable-length"):
        parse_midi_bytes(build() + mtrk(bytes([0x80, 0x80])))


def test_four_byte_vlq_is_accepted():
    # 4-byte VLQ 81 80 80 00 encodes delta 0x0020_0000.
    payload = bytes([0x81, 0x80, 0x80, 0x00, 0xFF, 0x2F, 0x00])
    parsed = parse_midi_bytes(build() + mtrk(payload))
    assert parsed.tracks[0].eot_tick == 0x0020_0000


def test_orphan_note_off_is_ignored():
    payload = bytes([0, 0x80, 60, 0]) + eot()
    parsed = parse_midi_bytes(build() + mtrk(payload))
    assert parsed.notes == ()


def test_fifo_pairing_and_eot_closure():
    # Two overlapping C4 onsets: FIFO pairs the first off with the first on; the
    # second stays open and is closed at End-of-Track.
    payload = bytes([0, 0x90, 60, 10, 10, 0x90, 60, 20, 20, 0x80, 60, 0, 30, 0x90, 64, 30]) + eot(
        40
    )
    parsed = parse_midi_bytes(build() + mtrk(payload))
    notes = parsed.tracks[0].notes
    assert [(n.pitch, n.start_tick, n.end_tick, n.velocity) for n in notes] == [
        (60, 0, 30, 10),
        (60, 10, 100, 20),
        (64, 60, 100, 30),
    ]
    assert parsed.max_tick == 100


def test_track_name_decoding():
    name_event = bytes([0, 0xFF, 0x03, 5]) + b"Lead!"
    parsed = parse_midi_bytes(build() + mtrk(name_event + eot()))
    assert parsed.tracks[0].name == "Lead!"
    blank = bytes([0, 0xFF, 0x03, 0]) + bytes([0, 0xFF, 0x03, 1]) + b"X" + eot()
    assert parse_midi_bytes(build() + mtrk(blank)).tracks[0].name == "X"


def test_first_tempo_after_tick_zero_keeps_default_segment():
    payload = bytes([100, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20]) + eot()
    parsed = parse_midi_bytes(build() + mtrk(payload))
    assert [(s.start_tick, s.start_sec, s.us_per_quarter) for s in parsed.tempo_segments] == [
        (0, 0.0, 500_000),
        (100, pytest.approx(100 * 500_000 / (1_000_000.0 * 480)), 500_000),
    ]
    assert len(parsed.tempo_events) == 1


def test_time_signatures_merge_and_deduplicate():
    def ts(num, den_power):
        return bytes([0xFF, 0x58, 0x04, num, den_power, 24, 8])

    # Two same-tick 4/4 events collapse; the consecutive duplicate 3/4 is dropped.
    payload = bytes([0]) + ts(4, 2) + bytes([0]) + ts(4, 2)
    payload += bytes([10]) + ts(3, 2) + bytes([10]) + ts(3, 2)
    parsed = parse_midi_bytes(build() + mtrk(payload + eot()))
    assert [(t.tick, t.numerator, t.denominator) for t in parsed.time_signatures] == [
        (0, 4, 4),
        (10, 3, 4),
    ]


def test_same_tick_tempo_across_tracks_collapses_to_last():
    t0 = mtrk(bytes([0, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20]) + eot())
    t1 = mtrk(bytes([0, 0xFF, 0x51, 0x03, 0x0F, 0x42, 0x40]) + eot())
    parsed = parse_midi_bytes(build(midi_format=1, ntrks=2) + t0 + t1)
    assert [(e.track_index, e.us_per_quarter) for e in parsed.tempo_events] == [(1, 1_000_000)]
    assert parsed.tempo_segments == (TempoSegment(0, 0.0, 1_000_000),)


# ---------------------------------------------------------------------------
# tick_to_seconds
# ---------------------------------------------------------------------------


def test_tick_to_seconds_ppq():
    assert tick_to_seconds(0, PPQ, ONE_TEMPO) == 0.0
    assert tick_to_seconds(480, PPQ, ONE_TEMPO) == pytest.approx(0.5)
    assert tick_to_seconds(960, PPQ, ONE_TEMPO) == pytest.approx(1.0)


def test_tick_to_seconds_piecewise():
    segments = (
        TempoSegment(0, 0.0, 500_000),
        TempoSegment(960, 1.0, 250_000),
        TempoSegment(1920, 1.5, 500_000),
    )
    assert tick_to_seconds(959, PPQ, segments) == pytest.approx(959 / 960)
    assert tick_to_seconds(960, PPQ, segments) == pytest.approx(1.0)
    assert tick_to_seconds(1440, PPQ, segments) == pytest.approx(1.25)
    assert tick_to_seconds(1920, PPQ, segments) == pytest.approx(1.5)
    assert tick_to_seconds(2880, PPQ, segments) == pytest.approx(2.5)


def test_tick_to_seconds_smpte():
    assert tick_to_seconds(250, SMPTE_25, ONE_TEMPO) == pytest.approx(0.25)
    assert tick_to_seconds(1000, SMPTE_25, ONE_TEMPO) == pytest.approx(1.0)


def test_tick_to_seconds_rejects_negative_tick():
    with pytest.raises(MidiParseError):
        tick_to_seconds(-1, PPQ, ONE_TEMPO)
