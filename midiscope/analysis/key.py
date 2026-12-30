"""Duration-weighted Albrecht-Shanahan major/minor key correlation."""

import math
from dataclasses import dataclass

from midiscope.midi.model import ParsedMidi

PITCH_CLASSES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
ALBRECHT_SHANAHAN_MAJOR = (
    0.238,
    0.006,
    0.111,
    0.006,
    0.137,
    0.094,
    0.016,
    0.214,
    0.009,
    0.080,
    0.008,
    0.081,
)
ALBRECHT_SHANAHAN_MINOR = (
    0.220,
    0.006,
    0.104,
    0.123,
    0.019,
    0.103,
    0.012,
    0.214,
    0.062,
    0.022,
    0.061,
    0.052,
)


@dataclass(frozen=True, slots=True)
class KeyCandidate:
    tonic: str
    mode: str
    label: str
    score: float


@dataclass(frozen=True, slots=True)
class KeyResult:
    tonic: str | None
    mode: str | None
    label: str | None
    confidence: float
    top_candidates: tuple[KeyCandidate, ...]


def detect_key(parsed: ParsedMidi) -> KeyResult:
    pitched = [n for n in parsed.notes if n.channel != 9]
    chroma = [0.0] * 12
    for note in pitched:
        chroma[note.pitch % 12] += note.end_sec - note.start_sec
    if sum(chroma) <= 0.0:
        for note in pitched:
            chroma[note.pitch % 12] += 1.0
    mean = sum(chroma) / 12.0
    variance = sum((v - mean) ** 2 for v in chroma)
    if variance <= 1e-18:
        return KeyResult(None, None, None, 0.0, ())
    candidates = []
    for root, tonic in enumerate(PITCH_CLASSES):
        for mode, profile in (
            ("major", ALBRECHT_SHANAHAN_MAJOR),
            ("minor", ALBRECHT_SHANAHAN_MINOR),
        ):
            pm = sum(profile) / 12.0
            pv = sum((v - pm) ** 2 for v in profile)
            score = sum(
                (chroma[(root + i) % 12] - mean) * (profile[i] - pm) for i in range(12)
            ) / math.sqrt(variance * pv)
            candidates.append(KeyCandidate(tonic, mode, f"{tonic} {mode}", score))
    candidates.sort(
        key=lambda c: (
            -round(c.score, 9),
            0 if c.mode == "major" else 1,
            PITCH_CLASSES.index(c.tonic),
        )
    )
    first, second = candidates[:2]
    confidence = max(0.0, first.score) * min(1.0, max(0.0, first.score - second.score) / 0.25)
    return KeyResult(first.tonic, first.mode, first.label, confidence, (first, second))
