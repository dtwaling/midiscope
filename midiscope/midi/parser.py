"""Fail-closed Standard MIDI File (Format 0/1) parser (docs/spec.md Section 3.2--3.3)."""

from bisect import bisect_right
from collections import deque
from pathlib import Path
from struct import unpack

from midiscope.midi.model import (
    NoteEvent,
    ParsedMidi,
    TempoMetaEvent,
    TempoSegment,
    TimeDivision,
    TimeSignatureEvent,
    TrackData,
)

_DEFAULT_US_PER_QUARTER = 500_000
_SMPTE_FPS = {-24: 24.0, -25: 25.0, -29: 29.97, -30: 30.0}


class MidiParseError(ValueError):
    """Raised on any malformed, truncated, or unsupported SMF input."""


def _read_vlq(view: memoryview, offset: int) -> tuple[int, int]:
    """Decode a 1..4 byte VLQ at ``offset``; return ``(value, new_offset)``."""
    length = len(view)
    value = 0
    for _ in range(4):
        if offset >= length:
            raise MidiParseError("Truncated variable-length quantity")
        byte = view[offset]
        offset += 1
        value = (value << 7) | (byte & 0x7F)
        if (byte & 0x80) == 0:
            return value, offset
    raise MidiParseError("Variable-length quantity exceeds 4-byte SMF 1.0 maximum")


def _parse_header(data: bytes) -> tuple[int, int, TimeDivision, int]:
    if len(data) < 14:
        if data[:4] == b"RIFF":
            raise MidiParseError(
                "RIFF-wrapped RMID files are not supported; expected raw SMF MThd header"
            )
        raise MidiParseError("Truncated MIDI header")
    if data[:4] == b"RIFF":
        raise MidiParseError(
            "RIFF-wrapped RMID files are not supported; expected raw SMF MThd header"
        )
    if data[:4] != b"MThd":
        raise MidiParseError("Invalid MIDI header: expected MThd magic bytes")
    (mthd_len,) = unpack(">I", data[4:8])
    if mthd_len < 6:
        raise MidiParseError("Invalid MThd length")
    if 8 + mthd_len > len(data):
        raise MidiParseError("Truncated MIDI header")
    midi_format, ntrks, raw_div = unpack(">HHH", data[8:14])
    if midi_format not in (0, 1):
        raise MidiParseError(
            f"Unsupported SMF format {midi_format}; only formats 0 and 1 are supported"
        )
    if ntrks < 1:
        raise MidiParseError("MThd declares zero tracks")
    if midi_format == 0 and ntrks != 1:
        raise MidiParseError("SMF format 0 must declare exactly one track")
    if (raw_div & 0x8000) == 0:
        if raw_div == 0:
            raise MidiParseError("Invalid time division: zero ticks per quarter note")
        division = TimeDivision(False, raw_div, None, None)
    else:
        (signed_fps,) = unpack(">b", bytes([raw_div >> 8]))
        tpf = raw_div & 0xFF
        if signed_fps not in _SMPTE_FPS:
            raise MidiParseError(f"Unsupported SMPTE frame rate {signed_fps}")
        if tpf == 0:
            raise MidiParseError("Invalid time division: zero ticks per frame")
        division = TimeDivision(True, None, _SMPTE_FPS[signed_fps], tpf)
    return midi_format, ntrks, division, 8 + mthd_len


class _RawTrack:
    __slots__ = ("index", "name", "eot_tick", "notes", "tempos", "time_signatures")

    def __init__(self, index: int) -> None:
        self.index = index
        self.name: str | None = None
        self.eot_tick = 0
        self.notes: list[tuple[int, int, int, int, int, int]] = []
        self.tempos: list[tuple[int, int, int, int]] = []
        self.time_signatures: list[tuple[int, int, int, int, int]] = []


def _parse_track(view: memoryview, track_index: int) -> _RawTrack:
    raw = _RawTrack(track_index)
    length = len(view)
    if length == 0:
        raise MidiParseError("Missing End-of-Track (FF 2F 00) event")
    offset = 0
    abs_tick = 0
    running_status: int | None = None
    event_index = 0
    open_queues: dict[tuple[int, int], deque[tuple[int, int, int]]] = {}
    open_seq = 0

    def close_note(queue_key: tuple[int, int], end_tick: int) -> None:
        start_tick, start_vel, seq = open_queues[queue_key].popleft()
        raw.notes.append(
            (seq, track_index, queue_key[0], queue_key[1], start_vel, start_tick, end_tick)
        )

    while offset < length:
        delta, offset = _read_vlq(view, offset)
        abs_tick += delta
        if offset >= length:
            raise MidiParseError("Truncated event: missing status byte")
        b0 = view[offset]
        if 0x80 <= b0 <= 0xEF:
            running_status = b0
            offset += 1
            data_len = 1 if 0xC0 <= b0 <= 0xDF else 2
            if offset + data_len > length:
                raise MidiParseError("Truncated channel event data")
            data = [view[offset + i] for i in range(data_len)]
            if any(d >= 0x80 for d in data):
                raise MidiParseError("Invalid data byte >= 0x80 in channel event")
            offset += data_len
        elif b0 < 0x80:
            if running_status is None:
                raise MidiParseError("Data byte encountered without active running status")
            status = running_status
            d1 = b0
            offset += 1
            if 0xC0 <= status <= 0xDF:
                data = [d1]
            else:
                if offset >= length:
                    raise MidiParseError("Truncated running-status event data")
                d2 = view[offset]
                if d2 >= 0x80:
                    raise MidiParseError("Invalid data byte >= 0x80 in channel event")
                offset += 1
                data = [d1, d2]
        elif b0 in (0xF0, 0xF7):
            running_status = None
            offset += 1
            sysex_len, offset = _read_vlq(view, offset)
            if offset + sysex_len > length:
                raise MidiParseError("Truncated SysEx event payload")
            offset += sysex_len
            event_index += 1
            continue
        elif b0 == 0xFF:
            running_status = None
            offset += 1
            if offset >= length:
                raise MidiParseError("Truncated meta event")
            meta_type = view[offset]
            if meta_type >= 0x80:
                raise MidiParseError("Invalid meta event type byte")
            offset += 1
            meta_len, offset = _read_vlq(view, offset)
            if offset + meta_len > length:
                raise MidiParseError("Truncated meta event payload")
            payload = view[offset : offset + meta_len]
            offset += meta_len
            if meta_type == 0x2F:
                if meta_len != 0:
                    raise MidiParseError("End-of-Track meta event must have zero length")
                if offset != length:
                    raise MidiParseError("Trailing bytes after End-of-Track event")
                raw.eot_tick = abs_tick
                for key in sorted(open_queues):
                    while open_queues[key]:
                        close_note(key, abs_tick)
                event_index += 1
                return raw
            if meta_type == 0x51:
                if meta_len != 3:
                    raise MidiParseError("Set Tempo meta event must have length 3")
                us = (payload[0] << 16) | (payload[1] << 8) | payload[2]
                if us <= 0:
                    raise MidiParseError("Set Tempo meta event must be greater than zero")
                raw.tempos.append((abs_tick, track_index, event_index, us))
            elif meta_type == 0x58:
                if meta_len != 4:
                    raise MidiParseError("Time Signature meta event must have length 4")
                num = payload[0]
                dd = payload[1]
                if num < 1:
                    raise MidiParseError("Time Signature numerator must be >= 1")
                if dd > 30:
                    raise MidiParseError("Time Signature denominator power must be <= 30")
                raw.time_signatures.append((abs_tick, track_index, event_index, num, 1 << dd))
            elif meta_type == 0x03 and raw.name is None:
                name = bytes(payload).decode("utf-8", errors="replace").strip()
                if name:
                    raw.name = name
            event_index += 1
            continue
        else:
            raise MidiParseError(f"Illegal unescaped system status byte 0x{b0:02X} in SMF track")

        status = b0 if 0x80 <= b0 <= 0xEF else running_status
        assert status is not None
        kind = status & 0xF0
        channel = status & 0x0F
        pitch = data[0]
        velocity = data[1] if len(data) > 1 else 0
        if kind == 0x90 and velocity > 0:
            open_queues.setdefault((channel, pitch), deque()).append((abs_tick, velocity, open_seq))
            open_seq += 1
        elif kind == 0x80 or (kind == 0x90 and velocity == 0):
            queue = open_queues.get((channel, pitch))
            if queue:
                close_note((channel, pitch), abs_tick)
        event_index += 1

    raise MidiParseError("Missing End-of-Track (FF 2F 00) event")


def _build_tempo_segments(
    tempo_events: tuple[TempoMetaEvent, ...], division: TimeDivision
) -> tuple[TempoSegment, ...]:
    if not tempo_events:
        return (TempoSegment(0, 0.0, _DEFAULT_US_PER_QUARTER),)
    segments: list[TempoSegment]
    if tempo_events[0].tick == 0:
        segments = [TempoSegment(0, 0.0, tempo_events[0].us_per_quarter)]
        pending = tempo_events[1:]
    else:
        segments = [TempoSegment(0, 0.0, _DEFAULT_US_PER_QUARTER)]
        pending = tempo_events
    for event in pending:
        last = segments[-1]
        start_sec = last.start_sec + _delta_seconds(event.tick - last.start_tick, last, division)
        segments.append(TempoSegment(event.tick, start_sec, event.us_per_quarter))
    return tuple(segments)


def _delta_seconds(ticks: int, seg: TempoSegment, division: TimeDivision) -> float:
    if division.is_smpte:
        return ticks / (division.ticks_per_second or 1.0)
    return (ticks * seg.us_per_quarter) / (1_000_000.0 * (division.ticks_per_quarter or 1))


def tick_to_seconds(
    tick: int,
    division: TimeDivision,
    tempo_segments: tuple[TempoSegment, ...],
) -> float:
    """Convert an absolute tick into wall-clock seconds over a piecewise tempo map."""
    if tick < 0:
        raise MidiParseError("Tick must be >= 0")
    if division.is_smpte:
        if division.ticks_per_second is None:
            raise MidiParseError("Invalid SMPTE time division")
        return tick / division.ticks_per_second
    if division.ticks_per_quarter is None or division.ticks_per_quarter <= 0:
        raise MidiParseError("Invalid PPQ time division")
    if not tempo_segments:
        raise MidiParseError("Tempo map must contain at least one segment")
    seg = tempo_segments[bisect_right(tempo_segments, tick, key=lambda s: s.start_tick) - 1]
    return seg.start_sec + (
        ((tick - seg.start_tick) * seg.us_per_quarter) / (1_000_000.0 * division.ticks_per_quarter)
    )


def parse_midi_bytes(data: bytes) -> ParsedMidi:
    """Parse raw SMF bytes; raise :class:`MidiParseError` on any contract violation."""
    midi_format, ntrks, division, pos = _parse_header(data)
    total = len(data)
    raw_tracks: list[_RawTrack] = []
    view_all = memoryview(data)
    while pos < total:
        if pos + 8 > total:
            raise MidiParseError("Truncated chunk header")
        chunk_type, chunk_len = unpack(">4sI", data[pos : pos + 8])
        if pos + 8 + chunk_len > total:
            raise MidiParseError("Truncated chunk payload")
        chunk_view = view_all[pos + 8 : pos + 8 + chunk_len]
        pos += 8 + chunk_len
        if chunk_type == b"MThd":
            raise MidiParseError("Unexpected duplicate MThd chunk")
        if chunk_type == b"MTrk":
            if len(raw_tracks) >= ntrks:
                raise MidiParseError("Extra MTrk chunk exceeds MThd track count")
            raw_tracks.append(_parse_track(chunk_view, len(raw_tracks)))

    if len(raw_tracks) != ntrks:
        raise MidiParseError("Track count mismatch against MThd header")

    tempo_events = _merge_tempo(raw_tracks, division)
    time_signatures = _merge_time_signatures(raw_tracks, division, tempo_events)
    segments = _build_tempo_segments(tempo_events, division)

    tracks: list[TrackData] = []
    for raw in raw_tracks:
        notes = sorted(raw.notes, key=lambda n: (n[5], n[0]))
        tracks.append(
            TrackData(
                index=raw.index,
                name=raw.name,
                eot_tick=raw.eot_tick,
                notes=tuple(
                    NoteEvent(
                        track_index=n[1],
                        channel=n[2],
                        pitch=n[3],
                        velocity=n[4],
                        start_tick=n[5],
                        end_tick=n[6],
                        start_sec=tick_to_seconds(n[5], division, segments),
                        end_sec=tick_to_seconds(n[6], division, segments),
                    )
                    for n in notes
                ),
            )
        )
    merged: list[NoteEvent] = []
    for track in tracks:
        merged.extend(track.notes)
    merged.sort(key=lambda n: (n.start_tick, n.track_index))
    max_tick = max(t.eot_tick for t in tracks)
    return ParsedMidi(
        midi_format=midi_format,
        division=division,
        tracks=tuple(tracks),
        notes=tuple(merged),
        tempo_events=tempo_events,
        tempo_segments=segments,
        time_signatures=time_signatures,
        max_tick=max_tick,
        duration_sec=tick_to_seconds(max_tick, division, segments),
    )


def _merge_tempo(raw_tracks: list[_RawTrack], division: TimeDivision) -> tuple[TempoMetaEvent, ...]:
    entries: list[tuple[int, int, int, int]] = []
    for raw in raw_tracks:
        entries.extend(raw.tempos)
    entries.sort()
    collapsed: list[tuple[int, int, int, int]] = []
    for entry in entries:
        if collapsed and collapsed[-1][0] == entry[0]:
            collapsed[-1] = entry
        else:
            collapsed.append(entry)
    kept: list[tuple[int, int, int, int]] = []
    for entry in collapsed:
        if not kept or kept[-1][3] != entry[3]:
            kept.append(entry)
    events = tuple(
        TempoMetaEvent(tick, track_index, event_index, us, 0.0)
        for tick, track_index, event_index, us in kept
    )
    segments = _build_tempo_segments(events, division)
    return tuple(
        TempoMetaEvent(
            e.tick,
            e.track_index,
            e.event_index,
            e.us_per_quarter,
            tick_to_seconds(e.tick, division, segments),
        )
        for e in events
    )


def _merge_time_signatures(
    raw_tracks: list[_RawTrack], division: TimeDivision, tempo_events: tuple[TempoMetaEvent, ...]
) -> tuple[TimeSignatureEvent, ...]:
    segments = _build_tempo_segments(tempo_events, division)
    entries: list[tuple[int, int, int, int, int]] = []
    for raw in raw_tracks:
        entries.extend(raw.time_signatures)
    entries.sort()
    collapsed: list[tuple[int, int, int, int, int]] = []
    for entry in entries:
        if collapsed and collapsed[-1][0] == entry[0]:
            collapsed[-1] = entry
        else:
            collapsed.append(entry)
    kept: list[tuple[int, int, int, int, int]] = []
    for entry in collapsed:
        if not kept or (kept[-1][3], kept[-1][4]) != (entry[3], entry[4]):
            kept.append(entry)
    return tuple(
        TimeSignatureEvent(t, ti, ei, num, den, tick_to_seconds(t, division, segments))
        for t, ti, ei, num, den in kept
    )


def parse_midi_file(path: Path) -> ParsedMidi:
    """Read ``path`` as raw bytes and delegate to :func:`parse_midi_bytes`."""
    return parse_midi_bytes(Path(path).read_bytes())
