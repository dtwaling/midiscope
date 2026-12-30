"""Deterministic stdlib generator for every midiscope binary MIDI fixture.

All files are elementary synthetic scales, triads, and timing exercises
built from the exact byte-level construction specification in
``docs/spec.md`` Section 7.1--7.2. Output is byte-for-byte identical across
runs and platforms (``struct`` big-endian packing, no timestamps, no random
values, no network access, no external packages).
"""

import argparse
import struct
from collections.abc import Callable
from pathlib import Path

DEFAULT_OUT_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

VALID_FIXTURES: tuple[str, ...] = (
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

CORRUPT_FIXTURES: tuple[str, ...] = (
    "corrupt_bad_magic.mid",
    "corrupt_truncated_mtrk.mid",
    "corrupt_running_status_after_meta.mid",
    "corrupt_missing_eot.mid",
    "corrupt_format2.mid",
    "corrupt_vlq_overflow.mid",
)

ALL_FIXTURES: tuple[str, ...] = VALID_FIXTURES + CORRUPT_FIXTURES


# ---------------------------------------------------------------------------
# Encoding helpers
# ---------------------------------------------------------------------------


def vlq(value: int) -> bytes:
    """Encode a non-negative integer as a 1..4 byte SMF variable-length quantity."""
    if value < 0:
        raise ValueError("VLQ values must be non-negative")
    if value > 0x0FFFFFFF:
        raise ValueError("VLQ values must fit in 28 bits")
    chunks = [value & 0x7F]
    value >>= 7
    while value:
        chunks.append(0x80 | (value & 0x7F))
        value >>= 7
    return bytes(reversed(chunks))


def chunk(chunk_type: bytes, payload: bytes) -> bytes:
    """Wrap ``payload`` in an 8-byte ``<4sI>`` chunk header."""
    return struct.pack(">4sI", chunk_type, len(payload)) + payload


def header(midi_format: int, ntrks: int, division: int) -> bytes:
    """Build an ``MThd`` chunk (``length = 6``)."""
    return chunk(b"MThd", struct.pack(">HHH", midi_format, ntrks, division))


def track(events: list[tuple[int, bytes]]) -> bytes:
    """Build an ``MTrk`` chunk from ``(delta_ticks, raw_event_bytes)`` pairs."""
    payload = b"".join(vlq(delta) + raw for delta, raw in events)
    return chunk(b"MTrk", payload)


def meta(meta_type: int, payload: bytes) -> bytes:
    return bytes([0xFF, meta_type]) + vlq(len(payload)) + payload


def note_on(channel: int, pitch: int, velocity: int = 96) -> bytes:
    return bytes([0x90 | channel, pitch, velocity])


def note_off(channel: int, pitch: int, velocity: int = 64) -> bytes:
    return bytes([0x80 | channel, pitch, velocity])


def tempo_event(us_per_quarter: int) -> bytes:
    return meta(0x51, us_per_quarter.to_bytes(3, "big"))


def time_signature_event(numerator: int = 4, denominator_power: int = 2) -> bytes:
    return meta(0x58, bytes([numerator, denominator_power, 0x18, 0x08]))


def track_name(name: str) -> bytes:
    return meta(0x03, name.encode("utf-8"))


EOT = meta(0x2F, b"")


def sequential_notes(
    pitches: list[int],
    step_ticks: int,
    channel: int = 0,
    velocity: int = 96,
    running_status: bool = False,
) -> list[tuple[int, bytes]]:
    """Non-overlapping back-to-back notes, each lasting ``step_ticks``.

    With ``running_status=True`` every note-off is a ``Note On`` with velocity 0
    emitted as status-less running-status data bytes after one explicit ``0x90``.
    """
    events: list[tuple[int, bytes]] = []
    for index, pitch in enumerate(pitches):
        explicit = not running_status or index == 0
        on = note_on(channel, pitch, velocity) if explicit else bytes([pitch, velocity])
        off = bytes([pitch, 0]) if running_status else note_off(channel, pitch, 0)
        events.append((0, on))
        events.append((step_ticks, off))
    return events


def block_chords(
    chords: list[list[int]],
    duration_ticks: int,
    channel: int = 0,
    velocity: int = 100,
) -> list[tuple[int, bytes]]:
    """Back-to-back homophonic block chords: note-ons at ``t``, note-offs at ``t + duration``."""
    events: list[tuple[int, bytes]] = []
    for chord in chords:
        for pitch in chord:
            events.append((0, note_on(channel, pitch, velocity)))
        for pitch in chord:
            events.append((duration_ticks if pitch == chord[0] else 0, note_off(channel, pitch, 0)))
    return events


# ---------------------------------------------------------------------------
# Valid fixtures (SMF Format 0/1, exit code 0)
# ---------------------------------------------------------------------------


def _c_major_scale() -> bytes:
    conductor = track(
        [
            (0, track_name("Conductor")),
            (0, time_signature_event(4, 2)),
            (0, tempo_event(500_000)),
            (0, EOT),
        ]
    )
    events = sequential_notes(
        [60, 62, 64, 65, 67, 69, 71, 72], 480, velocity=96, running_status=True
    )
    events.append((0, EOT))
    return header(1, 2, 480) + conductor + track(events)


def _a_minor_scale() -> bytes:
    events = [(0, time_signature_event(4, 2)), (0, tempo_event(500_000))]
    events += sequential_notes([69, 71, 72, 74, 76, 77, 79, 81], 480, velocity=96)
    events.append((0, EOT))
    return header(0, 1, 480) + track(events)


def _c_major_chords() -> bytes:
    events = [(0, tempo_event(500_000))]
    events += block_chords([[60, 64, 67]] * 4, 480, velocity=100)
    events.append((0, EOT))
    return header(0, 1, 480) + track(events)


def _triad_progression() -> bytes:
    events = [(0, tempo_event(500_000))]
    events += block_chords(
        [[60, 64, 67], [57, 60, 64], [59, 62, 65], [60, 64, 68]], 960, velocity=100
    )
    events.append((0, EOT))
    return header(0, 1, 480) + track(events)


def _tempo_changes_multitrack() -> bytes:
    conductor = track(
        [
            (0, time_signature_event(4, 2)),
            (0, tempo_event(500_000)),
            (960, tempo_event(250_000)),
            (0, EOT),
        ]
    )
    lead = track(
        [
            (0, tempo_event(500_000)),
            (0, note_on(0, 60, 90)),
            (480, note_off(0, 60, 0)),
            (0, note_on(0, 64, 90)),
            (480, note_off(0, 64, 0)),
            (0, note_on(0, 67, 90)),
            (480, note_off(0, 67, 0)),
            (480, tempo_event(500_000)),
            (0, note_on(0, 72, 90)),
            (960, note_off(0, 72, 0)),
            (0, EOT),
        ]
    )
    events: list[tuple[int, bytes]] = []
    for index in range(6):
        pitch = 36 if index % 2 == 0 else 42
        events.append((0 if index == 0 else 240, note_on(9, pitch, 110)))
        events.append((240, note_off(9, pitch, 0)))
    events.append((240, EOT))
    return header(1, 3, 480) + conductor + lead + track(events)


def _estimated_tempo_no_meta() -> bytes:
    events = block_chords([[60, 64, 67]] * 16, 600, velocity=100)
    events.append((0, EOT))
    return header(0, 1, 480) + track(events)


def _zero_note_valid() -> bytes:
    return header(0, 1, 480) + track([(0, track_name("Empty")), (0, EOT)])


def _drums_only_ch10() -> bytes:
    events = [(0, tempo_event(500_000))]
    events += sequential_notes([36, 38, 42, 38], 480, channel=9, velocity=100)
    events.append((0, EOT))
    return header(0, 1, 480) + track(events)


def _smpte_25fps() -> bytes:
    raw_div = 0xE728  # -25 fps (0xE7), 40 ticks/frame -> 1000.0 ticks/s
    alien = chunk(b"XINF", b"TEST")
    events = [
        (0, note_on(0, 60, 100)),
        (0, note_on(0, 64, 100)),
        (0, note_on(0, 67, 100)),
        (1000, EOT),
    ]
    return header(0, 1, raw_div) + alien + track(events)


# ---------------------------------------------------------------------------
# Corrupt / unsupported fixtures (fail-closed, exit code 2)
# ---------------------------------------------------------------------------


def _corrupt_bad_magic() -> bytes:
    return b"NOT_A_MIDI_FILE!"


def _corrupt_truncated_mtrk() -> bytes:
    # MTrk header declares 64 payload bytes but only 8 bytes follow.
    return header(0, 1, 480) + struct.pack(">4sI", b"MTrk", 64) + bytes.fromhex("00903C6030803C40")


def _corrupt_running_status_after_meta() -> bytes:
    # Note On, then a Text Meta event cancelling running status, then a status-less data byte.
    payload = bytes.fromhex("00 90 3C 60 00 FF 01 02 48 69 30 3C 00 00 FF 2F 00")
    return header(0, 1, 480) + chunk(b"MTrk", payload)


def _corrupt_missing_eot() -> bytes:
    payload = bytes.fromhex("00903C6030803C40")
    return header(0, 1, 480) + chunk(b"MTrk", payload)


def _corrupt_format2() -> bytes:
    return header(2, 1, 480) + chunk(b"MTrk", bytes.fromhex("00FF2F00"))


def _corrupt_vlq_overflow() -> bytes:
    payload = bytes.fromhex("8180808000FF2F00")
    return header(0, 1, 480) + chunk(b"MTrk", payload)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_BUILDERS: dict[str, Callable[[], bytes]] = {
    "c_major_scale.mid": _c_major_scale,
    "a_minor_scale.mid": _a_minor_scale,
    "c_major_chords.mid": _c_major_chords,
    "triad_progression.mid": _triad_progression,
    "tempo_changes_multitrack.mid": _tempo_changes_multitrack,
    "estimated_tempo_no_meta.mid": _estimated_tempo_no_meta,
    "zero_note_valid.mid": _zero_note_valid,
    "drums_only_ch10.mid": _drums_only_ch10,
    "smpte_25fps.mid": _smpte_25fps,
    "corrupt_bad_magic.mid": _corrupt_bad_magic,
    "corrupt_truncated_mtrk.mid": _corrupt_truncated_mtrk,
    "corrupt_running_status_after_meta.mid": _corrupt_running_status_after_meta,
    "corrupt_missing_eot.mid": _corrupt_missing_eot,
    "corrupt_format2.mid": _corrupt_format2,
    "corrupt_vlq_overflow.mid": _corrupt_vlq_overflow,
}

assert len(_BUILDERS) == len(ALL_FIXTURES) == 15
assert tuple(_BUILDERS) == ALL_FIXTURES


def generate_all(out_dir: Path) -> dict[str, Path]:
    """Write every fixture into ``out_dir`` and return ``{name: path}``."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for name, builder in _BUILDERS.items():
        path = out_dir / name
        path.write_bytes(builder())
        paths[name] = path
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate deterministic MIDI test fixtures.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="output directory")
    args = parser.parse_args()
    paths = generate_all(args.out_dir)
    for name in ALL_FIXTURES:
        print(f"{name}: {paths[name].stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
