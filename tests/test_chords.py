import time

import pytest

from midiscope.analysis.chords import detect_chords
from midiscope.analysis.tempo import TempoResult, analyze_tempo
from midiscope.midi import parse_midi_bytes, parse_midi_file
from scripts.gen_fixtures import EOT, block_chords, header, note_on, tempo_event, track


@pytest.mark.parametrize(
    "name,labels,ends",
    [
        ("c_major_chords", ["C major"], [2.0]),
        (
            "triad_progression",
            ["C major", "A minor", "B diminished", "C augmented"],
            [1.0, 2.0, 3.0, 4.0],
        ),
        ("estimated_tempo_no_meta", ["C major"], [10.0]),
        ("smpte_25fps", ["C major"], [1.0]),
        ("c_major_scale", [], []),
        ("zero_note_valid", [], []),
        ("drums_only_ch10", [], []),
    ],
)
def test_chord_timeline(fixtures_dir, name, labels, ends):
    parsed = parse_midi_file(fixtures_dir / f"{name}.mid")
    spans = detect_chords(parsed, analyze_tempo(parsed))
    assert [s.chord for s in spans] == labels
    assert [s.end_sec for s in spans] == ends
    if spans:
        assert [s.start_sec for s in spans] == [0.0] + ends[:-1]
    for span in spans:
        assert span.score == pytest.approx(1.0)
        assert span.chord == f"{span.root} {span.quality}"
        assert 0 <= span.start_sec <= span.end_sec <= parsed.duration_sec


@pytest.mark.parametrize(
    "pitches,label,score",
    [
        ([60, 64, 67, 70], "C major", 3**0.5 / 2),
        ([64, 68, 72], "E augmented", 1.0),
        ([60, 67], "C major", (2 / 3) ** 0.5),
        (list(range(60, 72)), None, None),
    ],
)
def test_template_ties_and_threshold(pitches, label, score):
    parsed = parse_midi_bytes(
        header(0, 1, 480)
        + track([(0, tempo_event(500_000))] + block_chords([pitches], 480) + [(0, EOT)])
    )
    result = detect_chords(parsed, analyze_tempo(parsed))
    if label is None:
        assert result == ()
    else:
        assert len(result) == 1
        assert result[0].chord == label
        assert result[0].score == pytest.approx(score)


@pytest.mark.parametrize("duration,meta", [(0, True), (120, True), (120, False)])
def test_grace_and_partial_final_window(duration, meta):
    events = [(0, tempo_event(500_000))] if meta else []
    events += block_chords([[60, 64, 67]], duration) + [(0, EOT)]
    parsed = parse_midi_bytes(header(0, 1, 480) + track(events))
    spans = detect_chords(parsed, analyze_tempo(parsed))
    assert len(spans) == 1
    assert spans[0].chord == "C major"
    assert spans[0].start_sec == 0.0
    assert spans[0].end_sec == parsed.duration_sec
    assert spans[0].score == pytest.approx(1.0)


@pytest.mark.parametrize("gap,meta", [(0, True), (0x0FFFFFFF, True), (0x0FFFFFFF, False)])
def test_sustained_notes_and_rest_skip(gap, meta):
    events = [(0, tempo_event(500_000))] if meta else []
    events += [
        (gap, note_on(0, 60, 100)),
        (0, note_on(0, 64, 100)),
        (0, note_on(0, 67, 100)),
        (0x0FFFFFFF, EOT),
    ]
    parsed = parse_midi_bytes(header(0, 1, 480) + track(events))
    tempo = analyze_tempo(parsed)
    started = time.perf_counter()
    spans = detect_chords(parsed, tempo)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.2
    assert len(spans) == 1
    assert spans[0].chord == "C major"
    assert spans[0].end_sec == parsed.duration_sec
    assert spans[0].score == pytest.approx(1.0)


def test_positive_duration_suppresses_grace_fallback():
    events = [(0, tempo_event(500_000)), (0, note_on(0, 48, 100))]
    events += block_chords([[60, 64, 67]], 0) + [(480, EOT)]
    parsed = parse_midi_bytes(header(0, 1, 480) + track(events))
    assert detect_chords(parsed, analyze_tempo(parsed)) == ()


def test_rest_between_identical_chords_not_coalesced():
    events = [(0, tempo_event(500_000))] + block_chords([[60, 64, 67]], 480)
    events += [(480, b"\xff\x01\x00")] + block_chords([[60, 64, 67]], 480) + [(0, EOT)]
    parsed = parse_midi_bytes(header(0, 1, 480) + track(events))
    spans = detect_chords(parsed, TempoResult(120.0, "meta", ()))
    assert [(s.start_sec, s.end_sec) for s in spans] == [(0.0, 0.5), (1.0, 1.5)]
