"""Command-line I/O and error/exit-code boundary."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from midiscope.analysis import analyze_midi
from midiscope.midi import MidiParseError, parse_midi_file
from midiscope.report import render_json, render_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="midiscope",
        description="Analyze raw SMF Format 0/1 MIDI files.",
        epilog="Exit codes: 0 success; 2 unusable input/usage; 1 internal/output error.",
    )
    parser.add_argument("file", metavar="file.mid", help="input Standard MIDI File")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="output format")
    parser.add_argument("--out", metavar="PATH", help="write UTF-8 output instead of stdout")
    return parser


def _error(message: str, code: int) -> int:
    # Filenames and OS errors can contain newlines; diagnostics stay on one line.
    print(" ".join(message.splitlines()), file=sys.stderr)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)
    try:
        try:
            parsed = parse_midi_file(Path(args.file))
        except OSError as exc:
            return _error(f"midiscope: error: cannot read '{args.file}': {exc.strerror}", 2)
        except MidiParseError as exc:
            return _error(f"midiscope: error: {args.file}: {exc}", 2)
        report = analyze_midi(parsed, args.file)
        text = render_json(report) if args.format == "json" else render_markdown(report)
        try:
            if args.out is not None:
                Path(args.out).write_text(text, encoding="utf-8")
            else:
                sys.stdout.write(text)
                sys.stdout.flush()
        except OSError as exc:
            if args.out is None:
                # Close the failed stream so shutdown cannot retry its buffered
                # output and replace exit 1 with 120. close() may flush again,
                # but the real stdout wrapper still closes when that flush fails.
                try:
                    sys.stdout.close()
                except OSError:
                    pass
            target = args.out if args.out is not None else "stdout"
            return _error(f"midiscope: internal error: cannot write '{target}': {exc.strerror}", 1)
    except Exception as exc:
        return _error(f"midiscope: internal error: {type(exc).__name__}: {exc}", 1)
    return 0


def entrypoint() -> None:
    raise SystemExit(main())
