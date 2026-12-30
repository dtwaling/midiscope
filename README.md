# midiscope

`midiscope` is a hobby MIDI file analysis CLI that reports key detection, tempo, a triad chord timeline, and summary statistics as Markdown or JSON.

It reads raw Standard MIDI Files (SMF Format 0 and 1), uses a standard-library SMF parser with **zero runtime dependencies**, and makes no network requests during analysis. Both output formats use one canonical report dictionary and carry the same rounded values.

## Install

Requires **Python 3.11 or newer**. midiscope is not on PyPI; install from source.

Choose one installer:

```sh
uv tool install git+https://github.com/dtwaling/midiscope.git
```

```sh
pipx install git+https://github.com/dtwaling/midiscope.git
```

```sh
# Run inside a Python virtual environment.
pip install git+https://github.com/dtwaling/midiscope.git
```

Or install from a local clone with `pip install .` inside a virtual environment.
For development and the fixture examples below:

```sh
git clone https://github.com/dtwaling/midiscope.git
cd midiscope
uv sync --python 3.11
```

`uv sync` creates `.venv` with the `midiscope` console script and development tools (`pytest`, `ruff`). The build backend and development tools are not runtime dependencies.

## Quickstart

With an installed CLI, analyze your own file using `midiscope path/to/file.mid`.
From the repository root after `uv sync`, the following commands use the checked-in
`c_major_chords.mid` fixture, an elementary synthetic triad exercise produced by
[`scripts/gen_fixtures.py`](scripts/gen_fixtures.py). Both examples below show actual CLI output from the same file.

### Markdown

```sh
uv run midiscope tests/fixtures/c_major_chords.mid --format md
```

```markdown
# midiscope Report: tests/fixtures/c&#95;major&#95;chords.mid

- Schema version: 1.0
- MIDI format: 0
- Time division: ppq (480 ticks/quarter)

## Summary

- Track count: 1
- Duration (s): 2.0
- Total notes: 12
- Note density (notes/s): 6.0
- Pitch range: MIDI 60..67
- Per-track note counts: Track 0: 12
- Time signatures: none

## Key Detection

- Key: C major (tonic: C, mode: major)
- Confidence: 0.8395
- Top candidates:
  1. C major (tonic: C, mode: major, score: 0.8395)
  2. C minor (tonic: C, mode: minor, score: 0.5583)

## Tempo

- BPM: 120.0
- Source: meta
- Tempo changes:
  - tick 0 (0.0 s): 120.0 BPM

## Chord Timeline

- Method: best-effort windowed triad matching

| Start (s) | End (s) | Chord | Root | Quality | Score |
| --- | --- | --- | --- | --- | --- |
| 0.0 | 2.0 | C major | C | major | 1.0 |
```

The raw Markdown escapes syntax characters in literal values: `&#95;` renders as an underscore.

### JSON

```sh
uv run midiscope tests/fixtures/c_major_chords.mid --format json
```

```json
{
  "schema_version": "1.0",
  "file": "tests/fixtures/c_major_chords.mid",
  "midi_format": 0,
  "time_division": {
    "type": "ppq",
    "ticks_per_quarter": 480,
    "smpte_fps": null,
    "ticks_per_frame": null
  },
  "summary": {
    "track_count": 1,
    "duration_sec": 2.0,
    "total_note_count": 12,
    "note_density": 6.0,
    "pitch_range": {
      "min_midi": 60,
      "max_midi": 67
    },
    "per_track_note_counts": [
      12
    ],
    "time_signatures": []
  },
  "key": {
    "tonic": "C",
    "mode": "major",
    "label": "C major",
    "confidence": 0.8395,
    "top_candidates": [
      {
        "tonic": "C",
        "mode": "major",
        "label": "C major",
        "score": 0.8395
      },
      {
        "tonic": "C",
        "mode": "minor",
        "label": "C minor",
        "score": 0.5583
      }
    ]
  },
  "tempo": {
    "bpm": 120.0,
    "source": "meta",
    "tempo_changes": [
      {
        "tick": 0,
        "time_sec": 0.0,
        "bpm": 120.0
      }
    ]
  },
  "chords": {
    "method": "best-effort windowed triad matching",
    "timeline": [
      {
        "start_sec": 0.0,
        "end_sec": 2.0,
        "root": "C",
        "quality": "major",
        "chord": "C major",
        "score": 1.0
      }
    ]
  }
}
```

## What it reports

- **Container information:** schema version (`"1.0"`), input path exactly as supplied, SMF format, and PPQ or SMPTE time division. PPQ gives ticks per quarter; SMPTE gives frames per second (`24.0`, `25.0`, `29.97`, or `30.0`) and ticks per frame. Inapplicable division fields are `null`.
- **Summary:** track count (including empty tracks), playback duration, total and per-track note counts, note density in notes/second, non-percussion MIDI pitch range, and merged time-signature events with ticks and seconds. Density is `0.0` for zero duration; pitch range is `null` without pitched notes; absent time signatures produce an empty list.
- **Key detection:** one global major/minor key with tonic, mode, label, correlation-based confidence in `[0, 1]`, and the two top-scoring candidates (winner and runner-up). Undetectable keys have `null` tonic/mode/label and an empty candidate list.
- **Tempo:** BPM and its source -- `meta` for `FF 51` events, `estimated` for note-onset estimation, or `unestimable` with `null` BPM. Merged tempo changes include tick, seconds, and BPM; the list is empty unless the source is `meta`.
- **Chord timeline:** time-ordered, coalesced triad spans with start/end seconds, root, quality, chord label, and match score. The method is `best-effort windowed triad matching`.

The byte-faithful JSON Schema Draft 2020-12 schema is in
[`tests/fixtures/schema.json`](tests/fixtures/schema.json).
JSON uses two-space indentation, the key order shown above, and a trailing newline.
Times, density, confidence, and scores use four decimal places of rounding; BPM uses two.
Rounding uses Python `round(x, ndigits)`, normalizes `-0.0` to `0.0`, and does not pad trailing zeros.
Markdown prints the same rounded values.

## CLI reference

```text
midiscope file.mid [--format {md,json}] [--out PATH]
```

| Argument | Meaning |
| --- | --- |
| `file.mid` | Required positional path to a raw SMF Format 0 or 1 file. |
| `--format md\|json` | Output format; `md` is the default. |
| `--out PATH` | Write the UTF-8 report to `PATH` instead of stdout, overwriting an existing file. The parent directory must exist. |
| `-h`, `--help` | Show usage, arguments, options, and exit codes. |

For example, `midiscope path/to/file.mid --format json --out report.json`
writes the same report text as the stdout invocation and prints nothing on success.

### Exit codes and diagnostics

| Code | Meaning | Output |
| --- | --- | --- |
| `0` | Success (including `--help`). | Report on stdout, or empty stdout with `--out`; stderr is empty. Help prints usage instead of a report. |
| `1` | Internal/output error: an unexpected exception or a report that cannot be written to a file or stdout. | One `midiscope: internal error: ...` diagnostic on stderr. |
| `2` | Input error: invalid command-line usage, missing/unreadable input, a directory, or malformed, truncated, or unsupported MIDI. | One `midiscope: error: ...` diagnostic on stderr; usage errors also print usage. |

Failures do not print Python tracebacks. Diagnostics are single-line messages.
Input and analysis failures produce no report on stdout; an output failure can occur
after a partial write, so neither stdout nor an output file is guaranteed to be empty in that case.

## Development

From the repository root:

```sh
uv sync
uv run pytest
uv run ruff check .
```

Regenerate the binary fixtures deterministically:

```sh
uv run python scripts/gen_fixtures.py
```

The generator uses only the standard library, with no timestamps, random values,
or network access. It produces byte-identical synthetic scale, triad, timing, and
malformed-input fixtures across runs; it does not use commercial recordings or songs.

## Known Limitations

- **Triads only:** Chord matching considers major, minor, diminished, and augmented triads over 1-beat windows (`cosine >= 0.65`, `active_pcs >= 2`). Seventh, extended, suspended, power-chord, pedal-bass, and rapid cross-beat arpeggio textures project onto the nearest triad approximation or are suppressed if monophonic or below threshold.
- **One global key:** Albrecht-Shanahan (2013) pitch-class duration correlation detects a prevailing major/minor key. Mid-piece modulations, modal distinctions (such as Dorian versus natural minor), and alternative enharmonic key spellings (`F#` versus `Gb`) are not modeled.
- **Onset tempo ambiguity:** Without `FF 51` tempo events, estimation returns a single global pulse in `[40, 240]` BPM. It cannot recover mid-piece tempo curves; syncopated textures can produce metrical-level (`0.5x` / `2x` or compound-meter `3:2`) ambiguity. Fewer than two onset clusters yield `source: "unestimable"`.
- **General MIDI Channel 10 convention:** Zero-indexed `channel == 9` is treated as unpitched percussion. It counts toward note totals, density, and onset tempo estimation, but not pitch range, key detection, or chord matching. Non-GM files putting pitched instruments on Channel 10 will lose that channel from tonal analysis.
- **Strict SMF 1.0 parsing:** Only raw SMF Format 0 and 1 are supported. Format 2, RIFF-wrapped MIDI (`RMID`), and non-compliant legacy files that reuse running status across Meta/SysEx events or omit `FF 2F 00` are rejected with exit code `2`.
- **File analysis only:** No audio input (`wav`/`mp3`), MIDI playback, GUI, database caching, or streaming chunk optimization. Package publishing is not currently provided; install from source as above.

## License

[MIT](LICENSE).
