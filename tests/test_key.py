import pytest

from midiscope.analysis.key import detect_key
from midiscope.midi import parse_midi_bytes, parse_midi_file
from scripts.gen_fixtures import EOT, header, sequential_notes, track


@pytest.mark.parametrize(
    "name,label,confidence,candidates,scores",
    [
        ("c_major_scale", "C major", 0.6350, ["C major", "F major"], [0.9051, 0.7297]),
        ("a_minor_scale", "A minor", 0.2949, ["A minor", "D minor"], [0.8414, 0.7538]),
        ("c_major_chords", "C major", 0.8395, ["C major", "C minor"], [0.8395, 0.5583]),
    ],
)
def test_key_correlations(fixtures_dir, name, label, confidence, candidates, scores):
    key = detect_key(parse_midi_file(fixtures_dir / f"{name}.mid"))
    assert key.label == label == f"{key.tonic} {key.mode}"
    assert round(key.confidence, 4) == confidence
    assert [c.label for c in key.top_candidates] == candidates
    assert [round(c.score, 4) for c in key.top_candidates] == scores


@pytest.mark.parametrize(
    "pitches,duration,label",
    [
        ([69, 71, 72, 74, 76, 77, 80, 81], 480, "A minor"),
        ([60, 62, 64, 65, 67, 69, 71, 72], 0, "C major"),
        (list(range(60, 72)), 480, None),
        (list(range(60, 72)), 0, None),
    ],
)
def test_chroma_fallback_and_variance(pitches, duration, label):
    parsed = parse_midi_bytes(
        header(0, 1, 480) + track(sequential_notes(pitches, duration) + [(0, EOT)])
    )
    result = detect_key(parsed)
    assert result.label == label
    assert 0 <= result.confidence <= 1
    assert len(result.top_candidates) == (2 if label else 0)


@pytest.mark.parametrize("name", ["zero_note_valid", "drums_only_ch10"])
def test_no_tonal_evidence(fixtures_dir, name):
    result = detect_key(parse_midi_file(fixtures_dir / f"{name}.mid"))
    assert (result.tonic, result.mode, result.label, result.confidence, result.top_candidates) == (
        None,
        None,
        None,
        0.0,
        (),
    )
