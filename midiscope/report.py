"""Canonical rounded report dictionary and its JSON/Markdown presentations."""

import json
from typing import Any

from midiscope.analysis import AnalysisReport

SCHEMA_VERSION = "1.0"
CHORD_METHOD_LABEL = "best-effort windowed triad matching"


def _r(val: float, ndigits: int) -> float:
    rounded = round(val, ndigits)
    return 0.0 if rounded == 0.0 else rounded


def to_report_dict(report: AnalysisReport) -> dict[str, Any]:
    stats, key, tempo, div = report.stats, report.key, report.tempo, report.division
    return {
        "schema_version": SCHEMA_VERSION,
        "file": report.source_path,
        "midi_format": report.midi_format,
        "time_division": {
            "type": "smpte" if div.is_smpte else "ppq",
            "ticks_per_quarter": div.ticks_per_quarter,
            "smpte_fps": div.smpte_fps,
            "ticks_per_frame": div.ticks_per_frame,
        },
        "summary": {
            "track_count": stats.track_count,
            "duration_sec": _r(stats.duration_sec, 4),
            "total_note_count": stats.total_note_count,
            "note_density": _r(stats.note_density, 4),
            "pitch_range": {
                "min_midi": stats.pitch_range.min_midi,
                "max_midi": stats.pitch_range.max_midi,
            }
            if stats.pitch_range
            else None,
            "per_track_note_counts": list(stats.per_track_note_counts),
            "time_signatures": [
                {
                    "tick": e.tick,
                    "time_sec": _r(e.time_sec, 4),
                    "numerator": e.numerator,
                    "denominator": e.denominator,
                }
                for e in stats.time_signatures
            ],
        },
        "key": {
            "tonic": key.tonic,
            "mode": key.mode,
            "label": key.label,
            "confidence": _r(key.confidence, 4),
            "top_candidates": [
                {"tonic": c.tonic, "mode": c.mode, "label": c.label, "score": _r(c.score, 4)}
                for c in key.top_candidates
            ],
        },
        "tempo": {
            "bpm": _r(tempo.bpm, 2) if tempo.bpm is not None else None,
            "source": tempo.source,
            "tempo_changes": [
                {"tick": e.tick, "time_sec": _r(e.time_sec, 4), "bpm": _r(e.bpm, 2)}
                for e in tempo.tempo_changes
            ],
        },
        "chords": {
            "method": CHORD_METHOD_LABEL,
            "timeline": [
                {
                    "start_sec": _r(c.start_sec, 4),
                    "end_sec": _r(c.end_sec, 4),
                    "root": c.root,
                    "quality": c.quality,
                    "chord": c.chord,
                    "score": _r(c.score, 4),
                }
                for c in report.chords
            ],
        },
    }


def render_json(report: AnalysisReport) -> str:
    return json.dumps(to_report_dict(report), indent=2) + "\n"


def _literal(value: object) -> str:
    """Encode Markdown/HTML syntax once, preserving literal text in all contexts.

    Character references cannot become Markdown delimiters after decoding. Encode
    line breaks and tabs too, so input cannot inject new blocks or table rows.
    Encode boundary spaces so heading and table parsing cannot trim the value.
    """
    text = str(value)
    start = len(text) - len(text.lstrip(" "))
    end = len(text.rstrip(" "))
    return "".join(
        f"&#{ord(char)};"
        if char in "&<>\\|\r\n\t`*_[]~#" or (char == " " and (i < start or i >= end))
        else char
        for i, char in enumerate(text)
    )


def render_markdown(report: AnalysisReport) -> str:
    d = to_report_dict(report)
    s, k, t, c, div = (d[name] for name in ("summary", "key", "tempo", "chords", "time_division"))
    division = (
        f"ppq ({div['ticks_per_quarter']} ticks/quarter)"
        if div["type"] == "ppq"
        else f"smpte ({div['smpte_fps']} fps, {div['ticks_per_frame']} ticks/frame)"
    )
    pitch = s["pitch_range"]
    pitch_text = f"MIDI {pitch['min_midi']}..{pitch['max_midi']}" if pitch else "none"
    counts = ", ".join(f"Track {i}: {n}" for i, n in enumerate(s["per_track_note_counts"]))
    lines = [
        f"# midiscope Report: {_literal(d['file'])}",
        "",
        f"- Schema version: {_literal(d['schema_version'])}",
        f"- MIDI format: {d['midi_format']}",
        f"- Time division: {division}",
        "",
        "## Summary",
        "",
        f"- Track count: {s['track_count']}",
        f"- Duration (s): {s['duration_sec']}",
        f"- Total notes: {s['total_note_count']}",
        f"- Note density (notes/s): {s['note_density']}",
        f"- Pitch range: {pitch_text}",
        f"- Per-track note counts: {counts}",
        "- Time signatures:" if s["time_signatures"] else "- Time signatures: none",
    ]
    lines.extend(
        f"  - tick {e['tick']} ({e['time_sec']} s): {e['numerator']}/{e['denominator']}"
        for e in s["time_signatures"]
    )
    key_text = (
        f"{_literal(k['label'])} (tonic: {_literal(k['tonic'])}, mode: {_literal(k['mode'])})"
        if k["label"] else "none"
    )
    lines.extend(
        [
            "",
            "## Key Detection",
            "",
            f"- Key: {key_text}",
            f"- Confidence: {k['confidence']}",
            "- Top candidates:" if k["top_candidates"] else "- Top candidates: none",
        ]
    )
    lines.extend(
        f"  {i}. {_literal(v['label'])} (tonic: {_literal(v['tonic'])}, "
        f"mode: {_literal(v['mode'])}, score: {v['score']})"
        for i, v in enumerate(k["top_candidates"], 1)
    )
    lines.extend(
        [
            "",
            "## Tempo",
            "",
            f"- BPM: {t['bpm'] if t['bpm'] is not None else 'none'}",
            f"- Source: {_literal(t['source'])}",
            "- Tempo changes:" if t["tempo_changes"] else "- Tempo changes: none",
        ]
    )
    lines.extend(
        f"  - tick {e['tick']} ({e['time_sec']} s): {e['bpm']} BPM" for e in t["tempo_changes"]
    )
    lines.extend(["", "## Chord Timeline", "", f"- Method: {_literal(c['method'])}"])
    if c["timeline"]:
        lines.extend(
            [
                "",
                "| Start (s) | End (s) | Chord | Root | Quality | Score |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        lines.extend(
            "| "
            + " | ".join(
                _literal(row[name])
                for name in ("start_sec", "end_sec", "chord", "root", "quality", "score")
            )
            + " |"
            for row in c["timeline"]
        )
    else:
        lines.append("- Chords: none")
    return "\n".join(lines) + "\n"
