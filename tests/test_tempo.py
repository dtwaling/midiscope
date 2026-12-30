import pytest

from midiscope.analysis.tempo import analyze_tempo
from midiscope.midi import parse_midi_bytes, parse_midi_file
from scripts.gen_fixtures import EOT, header, note_off, note_on, tempo_event, track


@pytest.mark.parametrize(
    "name,bpm,source,count",
    [
        ("c_major_scale", 120.0, "meta", 1),
        ("tempo_changes_multitrack", 144.0, "meta", 3),
        ("estimated_tempo_no_meta", 96.0, "estimated", 0),
        ("smpte_25fps", None, "unestimable", 0),
        ("zero_note_valid", None, "unestimable", 0),
    ],
)
def test_tempo_sources(fixtures_dir, name, bpm, source, count):
    result = analyze_tempo(parse_midi_file(fixtures_dir / f"{name}.mid"))
    assert (result.bpm, result.source, len(result.tempo_changes)) == (bpm, source, count)
    if count == 3:
        assert [(c.tick, c.time_sec, c.bpm) for c in result.tempo_changes] == [
            (0, 0.0, 120.0),
            (960, 1.0, 240.0),
            (1920, 1.5, 120.0),
        ]


@pytest.mark.parametrize("division,end,expected", [(480, 0, 240), (0xE728, 2000, 150)])
def test_meta_zero_duration_and_smpte(division, end, expected):
    events = (
        [(0, tempo_event(250_000)), (0, EOT)]
        if end == 0
        else [(1000, tempo_event(250_000)), (500, tempo_event(500_000)), (500, EOT)]
    )
    result = analyze_tempo(parse_midi_bytes(header(0, 1, division) + track(events)))
    assert result.bpm == expected
    assert result.source == "meta"


@pytest.mark.parametrize("spacing", [20, 4000])
def test_out_of_range_ioi(spacing):
    events = [(0, note_on(9, 36)), (0, note_off(9, 36)), (spacing, note_on(9, 36)), (0, EOT)]
    result = analyze_tempo(parse_midi_bytes(header(0, 1, 480) + track(events)))
    assert result.bpm is None
    assert result.source == "unestimable"


def test_quarter_pulse_with_eighth_subdivisions():
    # Eight quarter attacks, with an eighth subdivision on alternate beats.
    onsets = sorted(set(range(0, 3840, 480)) | set(range(240, 3840, 960)))
    events = []
    previous = 0
    for onset in onsets:
        events.extend([(onset - previous, note_on(9, 36)), (0, note_off(9, 36))])
        previous = onset
    events.append((480, EOT))
    result = analyze_tempo(parse_midi_bytes(header(0, 1, 480) + track(events)))
    assert result.source == "estimated"
    assert result.bpm == 120.0
