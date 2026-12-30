"""Report schema validation, JSON/Markdown parity, and CLI exit-code semantics."""

import copy
import json
import math
import os
import subprocess
from pathlib import Path

import pytest

from midiscope.analysis import analyze_midi
from midiscope.cli import main
from midiscope.midi import parse_midi_file
from midiscope.report import SCHEMA_VERSION, render_json, render_markdown, to_report_dict

VALID_FIXTURES = (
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
CORRUPT_FIXTURES = (
    "corrupt_bad_magic.mid",
    "corrupt_truncated_mtrk.mid",
    "corrupt_running_status_after_meta.mid",
    "corrupt_missing_eot.mid",
    "corrupt_format2.mid",
    "corrupt_vlq_overflow.mid",
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# --- stdlib subset validator for the JSON Schema draft 2020-12 fixture ---


def _type_matches(value, type_name):
    if type_name == "null":
        return value is None
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "object":
        return isinstance(value, dict)
    raise AssertionError(f"unsupported type {type_name}")


def _json_equal(a, b):
    # JSON Schema equality: 1 == 1.0
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def validate(instance, schema, path="$"):
    errors = []
    if "type" in schema:
        types = schema["type"]
        types = [types] if isinstance(types, str) else types
        if not any(_type_matches(instance, t) for t in types):
            return [f"{path}: expected type {types}, got {type(instance).__name__}"]
    if "const" in schema and not _json_equal(instance, schema["const"]):
        errors.append(f"{path}: expected const {schema['const']!r}, got {instance!r}")
    if "enum" in schema and not any(_json_equal(instance, e) for e in schema["enum"]):
        errors.append(f"{path}: value {instance!r} not in enum {schema['enum']}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {instance} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for i, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], f"{path}[{i}]"))
    if isinstance(instance, dict):
        for name in schema.get("required", ()):
            if name not in instance:
                errors.append(f"{path}: missing required property {name!r}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for name in instance:
                if name not in properties:
                    errors.append(f"{path}: additional property {name!r}")
        for name, sub in properties.items():
            if name in instance:
                errors.extend(validate(instance[name], sub, f"{path}.{name}"))
    if "anyOf" in schema:
        if not any(not validate(instance, sub, path) for sub in schema["anyOf"]):
            errors.append(f"{path}: no anyOf alternative matched")
    return errors


SCHEMA = json.loads(
    (PROJECT_ROOT / "tests" / "fixtures" / "schema.json").read_text(encoding="utf-8")
)


# --- helpers ---


def _report_dict(path: Path) -> dict:
    return to_report_dict(analyze_midi(parse_midi_file(path), str(path)))


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    """Run the installed console-script entry point (the binary `uv run midiscope` uses)."""
    return subprocess.run(
        [str(PROJECT_ROOT / ".venv" / "bin" / "midiscope"), *args],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
        check=False,
    )


def _leaf_strings(value) -> list[str]:
    """Every scalar in the dictionary rendered exactly as json.dumps / str show it."""
    if isinstance(value, dict):
        return [s for v in value.values() for s in _leaf_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _leaf_strings(v)]
    if value is None:
        return []
    return [str(value)]


def _expected_literal(value):
    # Independent expected serialization, not a decoder of renderer output.
    entities = dict(zip(
        "&<>\\|\r\n\t`*_[]~#",
        ("&#38;", "&#60;", "&#62;", "&#92;", "&#124;", "&#13;", "&#10;",
         "&#9;", "&#96;", "&#42;", "&#95;", "&#91;", "&#93;", "&#126;", "&#35;"),
        strict=True,
    ))
    text = str(value)
    leading = len(text) - len(text.lstrip(" "))
    trailing = len(text) - len(text.rstrip(" "))
    if leading == len(text):
        return "&#32;" * leading
    return (
        "&#32;" * leading
        + text.strip(" ").translate(str.maketrans(entities))
        + "&#32;" * trailing
    )


@pytest.mark.parametrize("name", [
    "plain.mid",
    "trailing.mid ",
    "  boundary.mid  ",
    "[name](link) ![logo](x.png) ~~strike~~.mid",
    "&amp; <tag> `code` **bold** _em_ \\ | #.mid",
    "line\r\nbreak\t.mid",
])
def test_cli_markdown_literal_filename_matches_json(fixtures_dir, tmp_path, name):
    path = tmp_path / name
    path.write_bytes((fixtures_dir / "c_major_scale.mid").read_bytes())
    md = _run_cli(str(path), "--format", "md")
    js = _run_cli(str(path), "--format", "json")
    assert md.returncode == js.returncode == 0
    assert md.stderr == js.stderr == ""
    data = json.loads(js.stdout)
    assert data["file"] == str(path)
    assert md.stdout.splitlines()[0] == "# midiscope Report: " + _expected_literal(data["file"])
    # Never unescape rendered text: that would hide double-encoding defects.
    assert js.stdout == render_json(analyze_midi(parse_midi_file(path), str(path)))


# --- schema ---


def test_schema_version_constant():
    assert SCHEMA_VERSION == "1.0"


def test_render_json_is_indented_dictionary_with_trailing_newline(fixtures_dir):
    path = fixtures_dir / "c_major_scale.mid"
    text = render_json(analyze_midi(parse_midi_file(path), str(path)))
    assert text.endswith("}\n")
    assert text.count("\n") > 10
    assert json.loads(text) == to_report_dict(analyze_midi(parse_midi_file(path), str(path)))


@pytest.mark.parametrize("name", VALID_FIXTURES)
def test_valid_fixture_conforms_to_spec_schema(fixtures_dir, name):
    d = _report_dict(fixtures_dir / name)
    assert validate(d, SCHEMA) == []
    assert list(d) == SCHEMA["required"]
    assert d["file"] == str(fixtures_dir / name)


@pytest.mark.parametrize("name", VALID_FIXTURES)
def test_markdown_conforms_to_renderer_contract(fixtures_dir, name):
    path = fixtures_dir / name
    d = _report_dict(path)
    md = render_markdown(analyze_midi(parse_midi_file(path), str(path)))
    assert md.endswith("\n") and md.isascii()
    assert f"# midiscope Report: {_expected_literal(d['file'])}" in md
    assert "- Schema version: 1.0" in md
    assert "- Method: best-effort windowed triad matching" in md
    # Every value in d appears as literal text in the Markdown report.
    for scalar in _leaf_strings(d):
        assert _expected_literal(scalar) in md
    for section in ("## Summary", "## Key Detection", "## Tempo", "## Chord Timeline"):
        assert section in md
    if d["chords"]["timeline"]:
        assert "| Start (s) | End (s) | Chord | Root | Quality | Score |" in md
    else:
        assert "- Chords: none" in md
    if d["key"]["label"] is None:
        assert "- Key: none" in md
    if d["tempo"]["bpm"] is None:
        assert "- BPM: none" in md
    if d["summary"]["pitch_range"] is None:
        assert "- Pitch range: none" in md


@pytest.mark.parametrize("name", VALID_FIXTURES)
def test_json_markdown_value_parity(fixtures_dir, name):
    path = fixtures_dir / name
    report = analyze_midi(parse_midi_file(path), str(path))
    d = json.loads(render_json(report))
    md = render_markdown(report)
    assert d == to_report_dict(report)
    for scalar in _leaf_strings(d):
        assert _expected_literal(scalar) in md
    # No negative zero leaks into either renderer.
    assert "-0.0" not in json.dumps(d)
    assert "-0.0" not in md


def test_expected_outcome_c_major_scale(fixtures_dir):
    d = _report_dict(fixtures_dir / "c_major_scale.mid")
    assert d["midi_format"] == 1
    assert d["time_division"] == {
        "type": "ppq", "ticks_per_quarter": 480, "smpte_fps": None, "ticks_per_frame": None,
    }
    assert d["summary"] == {
        "track_count": 2, "duration_sec": 4.0, "total_note_count": 8, "note_density": 2.0,
        "pitch_range": {"min_midi": 60, "max_midi": 72}, "per_track_note_counts": [0, 8],
        "time_signatures": [
            {"tick": 0, "time_sec": 0.0, "numerator": 4, "denominator": 4},
        ],
    }
    assert d["key"] == {
        "tonic": "C", "mode": "major", "label": "C major", "confidence": 0.635,
        "top_candidates": [
            {"tonic": "C", "mode": "major", "label": "C major", "score": 0.9051},
            {"tonic": "F", "mode": "major", "label": "F major", "score": 0.7297},
        ],
    }
    assert d["tempo"] == {
        "bpm": 120.0, "source": "meta",
        "tempo_changes": [{"tick": 0, "time_sec": 0.0, "bpm": 120.0}],
    }
    assert d["chords"] == {"method": "best-effort windowed triad matching", "timeline": []}


def test_expected_outcome_a_minor_scale(fixtures_dir):
    d = _report_dict(fixtures_dir / "a_minor_scale.mid")
    assert d["midi_format"] == 0
    assert d["summary"]["pitch_range"] == {"min_midi": 69, "max_midi": 81}
    assert d["summary"]["per_track_note_counts"] == [8]
    assert d["key"]["label"] == "A minor"
    assert d["key"]["confidence"] == 0.2949
    assert [(c["label"], c["score"]) for c in d["key"]["top_candidates"]] == [
        ("A minor", 0.8414), ("D minor", 0.7538),
    ]
    assert d["tempo"]["bpm"] == 120.0 and d["tempo"]["source"] == "meta"
    assert d["chords"]["timeline"] == []


def test_expected_outcome_c_major_chords(fixtures_dir):
    d = _report_dict(fixtures_dir / "c_major_chords.mid")
    assert d["summary"]["duration_sec"] == 2.0
    assert d["summary"]["total_note_count"] == 12
    assert d["summary"]["note_density"] == 6.0
    assert d["key"]["label"] == "C major"
    assert d["key"]["confidence"] == 0.8395
    assert d["chords"]["timeline"] == [
        {"start_sec": 0.0, "end_sec": 2.0, "root": "C", "quality": "major",
         "chord": "C major", "score": 1.0},
    ]


def test_expected_outcome_triad_progression(fixtures_dir):
    d = _report_dict(fixtures_dir / "triad_progression.mid")
    assert d["summary"]["duration_sec"] == 4.0
    assert d["summary"]["total_note_count"] == 12
    assert [(s["start_sec"], s["end_sec"], s["chord"], s["score"])
            for s in d["chords"]["timeline"]] == [
        (0.0, 1.0, "C major", 1.0), (1.0, 2.0, "A minor", 1.0),
        (2.0, 3.0, "B diminished", 1.0), (3.0, 4.0, "C augmented", 1.0),
    ]


def test_expected_outcome_tempo_changes_multitrack(fixtures_dir):
    d = _report_dict(fixtures_dir / "tempo_changes_multitrack.mid")
    assert d["summary"]["track_count"] == 3
    assert d["summary"]["duration_sec"] == 2.5
    assert d["summary"]["total_note_count"] == 10
    assert d["summary"]["note_density"] == 4.0
    assert d["summary"]["pitch_range"] == {"min_midi": 60, "max_midi": 72}
    assert d["summary"]["per_track_note_counts"] == [0, 4, 6]
    assert d["tempo"] == {
        "bpm": 144.0, "source": "meta",
        "tempo_changes": [
            {"tick": 0, "time_sec": 0.0, "bpm": 120.0},
            {"tick": 960, "time_sec": 1.0, "bpm": 240.0},
            {"tick": 1920, "time_sec": 1.5, "bpm": 120.0},
        ],
    }


def test_expected_outcome_estimated_tempo(fixtures_dir):
    d = _report_dict(fixtures_dir / "estimated_tempo_no_meta.mid")
    assert d["summary"]["duration_sec"] == 10.0
    assert d["summary"]["total_note_count"] == 48
    assert d["summary"]["note_density"] == 4.8
    assert d["tempo"] == {"bpm": 96.0, "source": "estimated", "tempo_changes": []}
    assert d["chords"]["timeline"] == [
        {"start_sec": 0.0, "end_sec": 10.0, "root": "C", "quality": "major",
         "chord": "C major", "score": 1.0},
    ]


def test_expected_outcome_zero_note(fixtures_dir):
    d = _report_dict(fixtures_dir / "zero_note_valid.mid")
    assert d["summary"] == {
        "track_count": 1, "duration_sec": 0.0, "total_note_count": 0, "note_density": 0.0,
        "pitch_range": None, "per_track_note_counts": [0], "time_signatures": [],
    }
    assert d["key"] == {
        "tonic": None, "mode": None, "label": None, "confidence": 0.0, "top_candidates": [],
    }
    assert d["tempo"] == {"bpm": None, "source": "unestimable", "tempo_changes": []}
    assert d["chords"] == {"method": "best-effort windowed triad matching", "timeline": []}


def test_expected_outcome_drums_only(fixtures_dir):
    d = _report_dict(fixtures_dir / "drums_only_ch10.mid")
    assert d["summary"]["duration_sec"] == 2.0
    assert d["summary"]["total_note_count"] == 4
    assert d["summary"]["note_density"] == 2.0
    assert d["summary"]["pitch_range"] is None
    assert d["summary"]["per_track_note_counts"] == [4]
    assert d["key"]["label"] is None
    assert d["key"]["confidence"] == 0.0
    assert d["key"]["top_candidates"] == []
    assert d["tempo"]["bpm"] == 120.0 and d["tempo"]["source"] == "meta"
    assert d["chords"]["timeline"] == []


def test_expected_outcome_smpte(fixtures_dir):
    d = _report_dict(fixtures_dir / "smpte_25fps.mid")
    assert d["time_division"] == {
        "type": "smpte", "ticks_per_quarter": None, "smpte_fps": 25.0, "ticks_per_frame": 40,
    }
    assert d["summary"]["duration_sec"] == 1.0
    assert d["summary"]["total_note_count"] == 3
    assert d["summary"]["note_density"] == 3.0
    assert d["summary"]["pitch_range"] == {"min_midi": 60, "max_midi": 67}
    assert d["tempo"]["bpm"] is None and d["tempo"]["source"] == "unestimable"
    timeline = d["chords"]["timeline"]
    assert len(timeline) == 1
    assert timeline[0]["start_sec"] == 0.0 and timeline[0]["end_sec"] == 1.0
    assert timeline[0]["chord"] == "C major" and timeline[0]["score"] == 1.0


def test_rounding_precision(fixtures_dir):
    d = _report_dict(fixtures_dir / "tempo_changes_multitrack.mid")
    floats = [v for v in d["tempo"]["tempo_changes"][0].values() if isinstance(v, float)]
    assert all(math.isfinite(v) for v in floats)
    rounded4 = [d["summary"]["duration_sec"], d["summary"]["note_density"],
                d["key"]["confidence"]]
    assert all(round(v, 4) == v for v in rounded4)
    assert round(d["tempo"]["bpm"], 2) == d["tempo"]["bpm"]


def test_validator_rejects_schema_violations():
    good = {
        "schema_version": "1.0", "file": "x.mid", "midi_format": 0,
        "time_division": {"type": "ppq", "ticks_per_quarter": 480, "smpte_fps": None,
                          "ticks_per_frame": None},
        "summary": {
            "track_count": 1, "duration_sec": 0.0, "total_note_count": 0, "note_density": 0.0,
            "pitch_range": None, "per_track_note_counts": [0], "time_signatures": [],
        },
        "key": {"tonic": None, "mode": None, "label": None, "confidence": 0.0,
                "top_candidates": []},
        "tempo": {"bpm": None, "source": "unestimable", "tempo_changes": []},
        "chords": {"method": "best-effort windowed triad matching", "timeline": []},
    }
    assert validate(good, SCHEMA) == []

    def broken(mutator):
        bad = copy.deepcopy(good)
        mutator(bad)
        return validate(bad, SCHEMA)

    assert broken(lambda b: b.update(midi_format=2))
    assert broken(lambda b: b.update(extra=1))
    assert broken(lambda b: b.pop("tempo"))
    assert broken(lambda b: b["summary"].update(note_density=-1.0))
    assert broken(lambda b: b["summary"].update(pitch_range={"min_midi": 200, "max_midi": 1}))
    assert broken(lambda b: b["summary"].update(per_track_note_counts=[]))
    assert broken(lambda b: b["key"].update(confidence=1.5))
    assert broken(lambda b: b["tempo"].update(source="guess"))
    assert broken(lambda b: b["chords"].update(method="random"))
    assert broken(
        lambda b: b["chords"].update(
            timeline=[{"start_sec": 0.0, "end_sec": 1.0, "root": "C", "quality": "minor",
                       "chord": "C minor", "score": 0.5}]
        )
    )
    assert broken(lambda b: b["time_division"].update(type="smtpe"))


# --- CLI ---


@pytest.mark.parametrize("fmt", ["md", "json"])
def test_cli_stdout_valid_file(fixtures_dir, capsys, fmt):
    path = fixtures_dir / "c_major_scale.mid"
    assert main([str(path), "--format", fmt]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    expected = (render_json if fmt == "json" else render_markdown)(
        analyze_midi(parse_midi_file(path), str(path))
    )
    assert captured.out == expected


@pytest.mark.parametrize("fmt", ["md", "json"])
def test_cli_closed_stdout_pipe_exits_cleanly(fixtures_dir, fmt):
    # Close the reader before spawn to avoid a race with the child's first write.
    reader, writer = os.pipe()
    os.close(reader)
    env = os.environ.copy()
    env.pop("PYTHONUNBUFFERED", None)  # Exercise buffered interpreter finalization.
    with os.fdopen(writer, "wb") as output:
        proc = subprocess.run(
            [str(PROJECT_ROOT / ".venv" / "bin" / "midiscope"),
             str(fixtures_dir / "c_major_scale.mid"), "--format", fmt],
            stdout=output, stderr=subprocess.PIPE, text=True,
            cwd=PROJECT_ROOT, env=env, timeout=10, check=False,
        )
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr == "midiscope: internal error: cannot write 'stdout': Broken pipe\n"


def test_cli_default_format_is_markdown(fixtures_dir, capsys):
    path = fixtures_dir / "c_major_scale.mid"
    assert main([str(path)]) == 0
    assert capsys.readouterr().out.startswith("# midiscope Report: ")


@pytest.mark.parametrize("name", VALID_FIXTURES)
def test_cli_json_stdout_conforms_to_schema_in_subprocess(fixtures_dir, name):
    proc = _run_cli(str(fixtures_dir / name), "--format", "json")
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    assert validate(json.loads(proc.stdout), SCHEMA) == []


@pytest.mark.parametrize("name", CORRUPT_FIXTURES)
def test_cli_corrupt_fixture_in_process(fixtures_dir, capsys, name):
    assert main([str(fixtures_dir / name)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("midiscope: error: ")
    assert "Traceback" not in captured.err
    assert len(captured.err.strip().splitlines()) == 1


@pytest.mark.parametrize("name", CORRUPT_FIXTURES)
def test_cli_corrupt_fixture_subprocess(fixtures_dir, name):
    proc = _run_cli(str(fixtures_dir / name))
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr.startswith("midiscope: error: ")
    assert "Traceback" not in proc.stderr
    assert len(proc.stderr.strip().splitlines()) == 1


def test_cli_missing_file_in_process(capsys, tmp_path):
    assert main([str(tmp_path / "nope.mid")]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("midiscope: error: cannot read '")
    assert "Traceback" not in captured.err


def test_cli_missing_file_subprocess(tmp_path):
    proc = _run_cli(str(tmp_path / "nope.mid"))
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr.startswith("midiscope: error: cannot read '")
    assert "Traceback" not in proc.stderr


def test_cli_directory_input_in_process(capsys, tmp_path):
    assert main([str(tmp_path)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("midiscope: error: cannot read '")
    assert "Traceback" not in captured.err


def test_cli_directory_input_subprocess(tmp_path):
    proc = _run_cli(str(tmp_path))
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr.startswith("midiscope: error: cannot read '")
    assert "Traceback" not in proc.stderr


def test_cli_invalid_format_in_process(capsys, fixtures_dir):
    assert main([str(fixtures_dir / "c_major_scale.mid"), "--format", "yaml"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "usage:" in captured.err
    assert "Traceback" not in captured.err


def test_cli_invalid_format_subprocess(fixtures_dir):
    proc = _run_cli(str(fixtures_dir / "c_major_scale.mid"), "--format", "yaml")
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert "usage:" in proc.stderr and "Traceback" not in proc.stderr


def test_cli_missing_positional_in_process(capsys):
    assert main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "usage:" in captured.err


def test_cli_missing_positional_subprocess():
    proc = _run_cli()
    assert proc.returncode == 2
    assert "usage:" in proc.stderr and proc.stdout == ""


def test_cli_help_in_process(capsys):
    assert main(["--help"]) == 0
    captured = capsys.readouterr()
    assert "usage: midiscope" in captured.out
    for word in ("--format", "--out", "file.mid"):
        assert word in captured.out
    assert captured.err == ""


def test_cli_help_subprocess():
    proc = _run_cli("--help")
    assert proc.returncode == 0
    assert "usage: midiscope" in proc.stdout
    assert proc.stderr == ""


@pytest.mark.parametrize("fmt", ["md", "json"])
def test_cli_out_writes_file_both_formats(fixtures_dir, capsys, tmp_path, fmt):
    path = fixtures_dir / "c_major_scale.mid"
    out = tmp_path / f"report.{fmt}"
    assert main([str(path), "--format", fmt, "--out", str(out)]) == 0
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    expected = (render_json if fmt == "json" else render_markdown)(
        analyze_midi(parse_midi_file(path), str(path))
    )
    assert out.read_text(encoding="utf-8") == expected


@pytest.mark.parametrize("fmt", ["md", "json"])
def test_cli_out_writes_file_both_formats_subprocess(fixtures_dir, tmp_path, fmt):
    path = fixtures_dir / "c_major_chords.mid"
    out = tmp_path / f"report.{fmt}"
    proc = _run_cli(str(path), "--format", fmt, "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "" and proc.stderr == ""
    expected = (render_json if fmt == "json" else render_markdown)(
        analyze_midi(parse_midi_file(path), str(path))
    )
    assert out.read_text(encoding="utf-8") == expected


def test_cli_out_overwrites_existing_file(fixtures_dir, capsys, tmp_path):
    out = tmp_path / "report.txt"
    out.write_text("stale", encoding="utf-8")
    assert main([str(fixtures_dir / "c_major_scale.mid"), "--out", str(out)]) == 0
    assert capsys.readouterr() == ("", "")
    assert out.read_text(encoding="utf-8").startswith("# midiscope Report: ")


def test_entrypoint_raises_system_exit(monkeypatch):
    import midiscope.cli as cli_module

    monkeypatch.setattr(cli_module, "main", lambda argv=None: 3)
    with pytest.raises(SystemExit) as info:
        cli_module.entrypoint()
    assert info.value.code == 3


def test_cli_out_missing_parent_dir_in_process(capsys, fixtures_dir, tmp_path):
    out = tmp_path / "missing_dir" / "report.md"
    assert main([str(fixtures_dir / "c_major_scale.mid"), "--out", str(out)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("midiscope: internal error: cannot write '")
    assert "Traceback" not in captured.err


def test_cli_internal_exception_in_analysis_in_process(capsys, fixtures_dir, monkeypatch):
    import midiscope.cli as cli_module

    def boom(parsed, source_path):
        raise ArithmeticError("injected analysis failure")

    monkeypatch.setattr(cli_module, "analyze_midi", boom)
    assert main([str(fixtures_dir / "c_major_scale.mid"), "--out", "unused.md"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "midiscope: internal error: ArithmeticError: injected analysis failure\n"
    )
    assert "Traceback" not in captured.err


def test_cli_out_missing_parent_dir_subprocess(fixtures_dir, tmp_path):
    out = tmp_path / "missing_dir" / "report.md"
    proc = _run_cli(str(fixtures_dir / "c_major_scale.mid"), "--out", str(out))
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert proc.stderr.startswith("midiscope: internal error: cannot write '")
    assert "Traceback" not in proc.stderr


def test_cli_internal_exception_in_process(capsys, fixtures_dir, monkeypatch):
    import midiscope.cli as cli_module

    def boom(report):
        raise RuntimeError("injected failure")

    monkeypatch.setattr(cli_module, "render_markdown", boom)
    assert main([str(fixtures_dir / "c_major_scale.mid")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "midiscope: internal error: RuntimeError: injected failure\n"
    assert "Traceback" not in captured.err


def test_cli_internal_exception_json_in_process(capsys, fixtures_dir, monkeypatch):
    import midiscope.cli as cli_module

    def boom(report):
        raise ValueError("injected failure")

    monkeypatch.setattr(cli_module, "render_json", boom)
    assert main([str(fixtures_dir / "c_major_scale.mid"), "--format", "json"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "midiscope: internal error: ValueError: injected failure\n"
    assert "Traceback" not in captured.err


def test_cli_out_path_is_directory_in_process(capsys, fixtures_dir, tmp_path):
    assert main([str(fixtures_dir / "c_major_scale.mid"), "--out", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("midiscope: internal error: cannot write '")
    assert "Traceback" not in captured.err


# --- installed console script ---


def test_console_script_installed_subprocess(fixtures_dir):
    venv_bin = PROJECT_ROOT / ".venv" / "bin" / "midiscope"
    assert venv_bin.is_file()
    proc = _run_cli(str(fixtures_dir / "c_major_scale.mid"), "--format", "json")
    assert proc.returncode == 0 and proc.stderr == ""
    assert validate(json.loads(proc.stdout), SCHEMA) == []
