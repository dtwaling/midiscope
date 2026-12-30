"""Boundary-compressed beat windows and best-effort triad matching.

A chronological sweep integrates velocity-weighted pitch activity. There are
O(N) windows/events and 128 fixed pitches, so rests and sustained notes cost
O(N log N), independent of elapsed beats. Long windows have constant activity;
their cosine is identical to the representative beat required by the contract.
"""

import math
from dataclasses import dataclass

from midiscope.analysis.key import PITCH_CLASSES
from midiscope.analysis.tempo import TempoResult
from midiscope.midi.model import ParsedMidi
from midiscope.midi.parser import tick_to_seconds

TRIAD_QUALITIES = (
    ("major", (0, 4, 7)),
    ("minor", (0, 3, 7)),
    ("diminished", (0, 3, 6)),
    ("augmented", (0, 4, 8)),
)


@dataclass(frozen=True, slots=True)
class ChordSpan:
    start_sec: float
    end_sec: float
    root: str
    quality: str
    chord: str
    score: float


def _match(weights):
    chroma = [sum(weights[pc::12]) for pc in range(12)]
    if sum(v > 0 for v in chroma) < 2:
        return None
    norm = math.sqrt(sum(v * v for v in chroma))
    if norm <= 1e-18:
        return None
    bass = next(p for p, weight in enumerate(weights) if weight > 0) % 12
    candidates = []
    for quality_rank, (quality, intervals) in enumerate(TRIAD_QUALITIES):
        for root in range(12):
            score = min(
                1.0, sum(chroma[(root + i) % 12] for i in intervals) / (norm * math.sqrt(3.0))
            )
            rank = (
                round(score, 6),
                int(root == bass),
                round(chroma[root] / norm, 9),
                -quality_rank,
                -root,
            )
            candidates.append((rank, root, quality, score))
    _, root, quality, score = max(candidates)
    return (PITCH_CLASSES[root], quality, score) if score >= 0.65 else None


def detect_chords(parsed: ParsedMidi, tempo_result: TempoResult) -> tuple[ChordSpan, ...]:
    pitched = [n for n in parsed.notes if n.channel != 9]
    if not pitched:
        return ()
    metrical = not parsed.division.is_smpte and tempo_result.source == "meta"
    boundaries = set()
    if metrical:
        width = parsed.division.ticks_per_quarter
        for n in pitched:
            start = n.start_tick // width
            last = start if n.end_tick == n.start_tick else (n.end_tick - 1) // width
            boundaries.update((start, start + 1, last, last + 1))

        def seconds(beat):
            return min(
                tick_to_seconds(beat * width, parsed.division, parsed.tempo_segments),
                parsed.duration_sec,
            )
    else:
        width = (
            min(1.5, max(0.25, 60.0 / round(tempo_result.bpm, 2)))
            if tempo_result.bpm is not None
            else 0.5
        )
        origin = min(n.start_sec for n in pitched)
        for n in pitched:
            start = math.floor((n.start_sec - origin) / width)
            last = max(start, math.floor((n.end_sec - origin - 1e-12) / width))
            boundaries.update((start, start + 1, last, last + 1))

        def seconds(beat):
            return min(origin + beat * width, parsed.duration_sec)

    events = sorted(
        event
        for n in pitched
        if n.end_sec > n.start_sec
        for event in ((n.start_sec, n.pitch, n.velocity), (n.end_sec, n.pitch, -n.velocity))
    )
    grace = sorted((n.start_sec, n.pitch, n.velocity) for n in pitched if n.start_sec == n.end_sec)
    activity = [0] * 128  # Integer velocities avoid residual activity after note-offs.
    event_idx = grace_idx = 0
    spans = []
    bounds = sorted(boundaries)
    for first, last in zip(bounds, bounds[1:], strict=False):
        w0, w1 = seconds(first), seconds(last)
        weights = [0.0] * 128
        # Advance to this window, applying releases/attacks at its left edge.
        while event_idx < len(events) and events[event_idx][0] <= w0:
            _, pitch, delta = events[event_idx]
            activity[pitch] += delta
            event_idx += 1
        cursor = w0
        while event_idx < len(events) and events[event_idx][0] < w1:
            when, pitch, delta = events[event_idx]
            dt = when - cursor
            if dt > 0:
                for p in range(128):
                    weights[p] += dt * (activity[p] / 127.0)
            activity[pitch] += delta
            cursor = when
            event_idx += 1
        for p in range(128):
            weights[p] += (w1 - cursor) * (activity[p] / 127.0)
        grace_weights = [0.0] * 128
        while grace_idx < len(grace):
            when, pitch, velocity = grace[grace_idx]
            if when >= w1 and not (when == w0 == w1):
                break
            if when >= w0:
                grace_weights[pitch] += 1e-4 * (velocity / 127.0)
            grace_idx += 1
        if not any(weights):
            weights = grace_weights
        match = _match(weights)
        if match is None:
            continue
        root, quality, score = match
        chord = f"{root} {quality}"
        start = w0
        if spans and spans[-1].chord == chord and abs(spans[-1].end_sec - w0) <= 1e-9:
            prev = spans.pop()
            a, b = prev.end_sec - prev.start_sec, w1 - w0
            score = (
                (a * prev.score + b * score) / (a + b) if a + b > 0 else (prev.score + score) / 2.0
            )
            start = prev.start_sec
        spans.append(ChordSpan(start, w1, root, quality, chord, score))
    return tuple(spans)
