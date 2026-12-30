import pytest

from midiscope.analysis.stats import PitchRange, compute_stats
from midiscope.midi import parse_midi_file


@pytest.mark.parametrize(
    "name,tracks,duration,total,counts,pitch",
    [
        ("c_major_scale", 2, 4.0, 8, (0, 8), PitchRange(60, 72)),
        ("tempo_changes_multitrack", 3, 2.5, 10, (0, 4, 6), PitchRange(60, 72)),
        ("zero_note_valid", 1, 0.0, 0, (0,), None),
        ("drums_only_ch10", 1, 2.0, 4, (4,), None),
        ("smpte_25fps", 1, 1.0, 3, (3,), PitchRange(60, 67)),
    ],
)
def test_summary_partition(fixtures_dir, name, tracks, duration, total, counts, pitch):
    parsed = parse_midi_file(fixtures_dir / f"{name}.mid")
    result = compute_stats(parsed)
    assert result.track_count == tracks
    assert result.duration_sec == duration
    assert result.total_note_count == total == sum(counts)
    assert result.per_track_note_counts == counts
    assert result.pitch_range == pitch
    assert result.note_density == (total / duration if duration else 0.0)
    assert result.time_signatures == parsed.time_signatures
