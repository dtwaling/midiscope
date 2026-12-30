"""Meta-tempo integration and bounded compound-IOI pulse estimation."""

import math
from dataclasses import dataclass

from midiscope.midi.model import ParsedMidi


@dataclass(frozen=True, slots=True)
class TempoChange:
    tick: int
    time_sec: float
    bpm: float


@dataclass(frozen=True, slots=True)
class TempoResult:
    bpm: float | None
    source: str
    tempo_changes: tuple[TempoChange, ...]


def analyze_tempo(parsed: ParsedMidi) -> TempoResult:
    if parsed.tempo_events:
        changes = tuple(
            TempoChange(e.tick, e.time_sec, 60_000_000.0 / e.us_per_quarter)
            for e in parsed.tempo_events
        )
        if parsed.duration_sec <= 0:
            return TempoResult(changes[0].bpm, "meta", changes)
        segments = [(s.start_sec, 60_000_000.0 / s.us_per_quarter) for s in parsed.tempo_segments]
        weighted = 0.0
        for i, (start, bpm) in enumerate(segments):
            end = segments[i + 1][0] if i + 1 < len(segments) else parsed.duration_sec
            weighted += max(0.0, min(end, parsed.duration_sec) - start) * bpm
        return TempoResult(weighted / parsed.duration_sec, "meta", changes)

    onsets = sorted(n.start_sec for n in parsed.notes)
    unique = []
    for onset in onsets:
        if unique and onset - unique[0] > 60.0:
            break
        if not unique or onset - unique[-1] > 0.015:
            unique.append(onset)
            if len(unique) >= 1500:
                break
    iois = []
    for i, onset in enumerate(unique):
        for later in unique[i + 1 :]:
            interval = later - onset
            if interval > 3.0:
                break
            if interval >= 0.10:
                iois.append(interval)
    if not iois:
        return TempoResult(None, "unestimable", ())

    def kernel(bpm):
        period = 60.0 / bpm
        return sum(
            math.exp(-((d - period) ** 2) / (2.0 * 0.02**2))
            + 0.50 * math.exp(-((d - 2.0 * period) ** 2) / (2.0 * 0.03**2))
            + 0.35 * math.exp(-((d - 0.5 * period) ** 2) / (2.0 * 0.015**2))
            for d in iois
        )

    coarse = max(
        range(40, 241),
        key=lambda b: (
            round(math.exp(-0.5 * math.log2(b / 120.0) ** 2) * kernel(b), 12),
            -abs(b - 120.0),
            -b,
        ),
    )
    fine = [round(coarse + 0.1 * k, 1) for k in range(-20, 21)]
    best = max(
        (b for b in fine if 40 <= b <= 240),
        key=lambda b: (
            round(kernel(b), 12),
            -abs(b - 120.0),
            -b,
        ),
    )
    return TempoResult(best, "estimated", ())
