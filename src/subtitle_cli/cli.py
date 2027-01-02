from __future__ import annotations

import argparse
import fcntl
import json
import math
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from .asr import ALIGNER, MODEL, capture, remove_context_echo
from .core import LANGUAGES, Cue, SubtitleError, atomic_write, write_json
from .deliver import VIDEO_MODES, default_delivery, deliver_project
from .formats import (
    FORMATS,
    protect_dialogue_prefix,
    quality,
    read_cues,
    render,
    validate,
)
from .layout import segment
from .translate import load_config, translate


def progress(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", file=sys.stderr, flush=True)


@contextmanager
def output_lock(directory: Path):
    state = directory / ".state"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / "lock").open("a") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SubtitleError(f"Another run is writing to {directory}") from None
        yield state


def select_formats(value: str) -> list[str]:
    formats = list(dict.fromkeys(part.strip() for part in value.split(",")))
    if not set(formats) <= set(FORMATS):
        raise argparse.ArgumentTypeError("Use srt, vtt or txt, separated by commas")
    return formats


def positive(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Expected a positive number of seconds")
    return number


def worker_count(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Expected an integer from 0 to 8") from None
    if not 0 <= number <= 8:
        raise argparse.ArgumentTypeError("Expected an integer from 0 to 8")
    return number


def replacement(value: str) -> tuple[str, str]:
    old, sign, new = value.partition("=")
    if not sign or not old.strip() or not new.strip() or "\n" in value:
        raise argparse.ArgumentTypeError("Use a non-empty original=replacement pair")
    return old.strip(), new.strip()


def export_tracks(args) -> None:
    emit = getattr(args, "emit", None) or progress
    media = args.input.expanduser().resolve(strict=True)
    name = args.name or media.stem
    if args.command == "translate" and args.name is None:
        name = name.removesuffix(f".{args.source}") or name
    if name in {".", ".."} or Path(name).name != name:
        raise SubtitleError("--name must be a filename stem")
    directory = (args.output or Path(name + ".subtitles")).expanduser().resolve()
    if getattr(args, "original_only", False) and args.also:
        raise SubtitleError("--original-only cannot be combined with --also")
    settings = (
        None if getattr(args, "original_only", False) else load_config(args.config)
    )

    with output_lock(directory) as state:
        context_echo_words_removed = 0
        if args.command == "translate":
            source = args.source
            cues = read_cues(media)
            duration = None
        else:
            original = capture(
                media,
                state,
                source=None if args.source == "auto" else args.source,
                model=args.asr_model,
                aligner=args.aligner,
                context=args.context,
                audio_track=args.audio_track,
                duration=args.duration,
                offline=args.offline,
                progress=progress,
            )
            original = remove_context_echo(original, args.context)
            context_echo_words_removed = original.get("context_echo_words_removed", 0)
            if context_echo_words_removed:
                emit(
                    f"ASR: removed {context_echo_words_removed} untimed prompt words"
                )
            source, duration = original["language"], original["duration_ms"]
            emit(f"Segmenting {LANGUAGES[source]} transcript")
            cues = segment(original, args.replace)
        validate(cues, duration)

        tracks = {source: cues}
        if settings is not None:
            for target in dict.fromkeys(["zh", "en", *args.also]):
                if target != source:
                    tracks[target] = translate(
                        cues,
                        source,
                        target,
                        settings,
                        state / "translations",
                        args.context,
                        progress,
                    )

        if "zh" in tracks:
            tracks["zh"] = [
                Cue(cue.start, cue.end, protect_dialogue_prefix(cue.text, "zh"))
                for cue in tracks["zh"]
            ]
        files = {}
        paths = []
        source_times = [(cue.start, cue.end) for cue in cues]
        for language, track in tracks.items():
            validate(track, duration)
            if [(cue.start, cue.end) for cue in track] != source_times:
                raise SubtitleError("Translated cues do not match the source timeline")
            for fmt in args.format:
                dest = directory / f"{name}.{language}.{fmt}"
                paths.append(dest)
                if dest.resolve() == media:
                    if (
                        args.command == "translate"
                        and language == source
                        and dest == media
                    ):
                        continue
                    raise SubtitleError("Output path would replace the input file")
                files[dest] = render(track, fmt)

        report = {language: quality(track) for language, track in tracks.items()}
        untranslated = []
        for path in sorted(state.glob("translations/untranslated.*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            untranslated.extend(data.get("cues", []))
        for dest, text in files.items():
            atomic_write(dest, text)
        write_json(
            directory / f"{name}.qa.json",
            {
                "source": source,
                "cues_per_track": len(cues),
                "audio_duration_ms": duration,
                "tracks": report,
                "source_replacements": getattr(args, "replace", []),
                "context_echo_words_removed": context_echo_words_removed,
                "untranslated": untranslated,
            },
        )
        for path in paths:
            print(path)
        emit(f"{len(cues)} aligned cues per track")
        for language, flags in report.items():
            emit(
                f"{language}: "
                + ", ".join(f"{len(ids)} {label}" for label, ids in flags.items())
            )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="subtitle",
        description="Local speech recognition and synchronized bilingual subtitle export.",
    )
    root.add_argument(
        "--version", action="version", version=f"%(prog)s {version('subtitle-cli')}"
    )
    sub = root.add_subparsers(dest="command", required=True)
    run = sub.add_parser(
        "run",
        help="Transcribe media locally and write paired Chinese and English tracks",
    )
    existing = sub.add_parser(
        "translate",
        help="Translate an existing UTF-8 SRT or VTT on its original timeline",
    )
    for command in (run, existing):
        command.add_argument("input", type=Path)
        command.add_argument("-o", "--output", type=Path, help="Output directory")
        command.add_argument(
            "--name", help="Output filename stem (defaults to the input stem)"
        )
        command.add_argument(
            "--format",
            type=select_formats,
            default=["srt"],
            help="Comma-separated srt,vtt,txt",
        )
        command.add_argument(
            "--also",
            action="append",
            choices=LANGUAGES,
            default=[],
            help="Extra language (repeatable)",
        )
        command.add_argument("--config", type=Path, help="LLM config TOML")
        command.add_argument(
            "--context",
            default="",
            help="Short list of names and terms for this recording",
        )
    run.add_argument(
        "--source",
        choices=["auto", *LANGUAGES],
        default="auto",
        help="Spoken language (default: auto)",
    )
    run.add_argument(
        "--asr-model",
        default=MODEL,
        help="Hugging Face model ID or local model directory",
    )
    run.add_argument(
        "--aligner",
        default=ALIGNER,
        help="Hugging Face model ID or local aligner directory",
    )
    run.add_argument(
        "--audio-track", type=int, default=0, help="Zero-based index among audio tracks"
    )
    run.add_argument(
        "--duration", type=positive, help="Process only the first N seconds"
    )
    run.add_argument(
        "--replace",
        action="append",
        default=[],
        type=replacement,
        help="Correct a known ASR spelling with original=replacement (repeatable)",
    )
    run.add_argument(
        "--offline",
        action="store_true",
        help="Require locally cached ASR and aligner weights",
    )
    run.add_argument(
        "--original-only",
        action="store_true",
        help="Export only the source track locally",
    )
    existing.add_argument("--source", choices=LANGUAGES, required=True)

    automatic = sub.add_parser(
        "make", help="Create paired subtitles for one file or a folder sequentially"
    )
    automatic.add_argument("input", type=Path)
    automatic.add_argument("-o", "--output", type=Path)
    automatic.add_argument("--source", choices=["auto", *LANGUAGES], default="auto")
    automatic.add_argument("--format", type=select_formats, default=["srt"])
    automatic.add_argument("--also", action="append", choices=LANGUAGES, default=[])
    automatic.add_argument("--config", type=Path)
    automatic.add_argument("--context", default="")
    automatic.add_argument("--offline", action="store_true")
    automatic.add_argument("--force", action="store_true")
    automatic.add_argument("--asr-model", default=MODEL)
    automatic.add_argument("--aligner", default=ALIGNER)
    automatic.add_argument("--audio-track", type=int, default=0)
    automatic.add_argument(
        "--extract-workers",
        type=worker_count,
        default=None,
        help="Parallel audio extraction workers for folder jobs (0 disables prefetch; default: auto)",
    )
    automatic.add_argument(
        "--deliver",
        type=Path,
        help="Also assemble a clean playback folder (videos + subtitles) at this path",
    )
    automatic.add_argument(
        "--video-mode",
        choices=VIDEO_MODES,
        help="How --deliver places source videos (default: link)",
    )

    pack = sub.add_parser(
        "deliver",
        help="Assemble a clean playback folder with videos and matching subtitles",
    )
    pack.add_argument(
        "project", type=Path, help="Output folder produced by make, run or translate"
    )
    pack.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Delivery folder (default: sibling <name>.delivery)",
    )
    pack.add_argument(
        "--meta",
        type=Path,
        help="Folder for JSON, status and cache files (requires --relocate)",
    )
    pack.add_argument(
        "--video-mode",
        choices=VIDEO_MODES,
        default="link",
        help="How source videos enter the delivery folder: link, copy, move or none (default: link)",
    )
    pack.add_argument(
        "--relocate",
        action="store_true",
        help="Move subtitles out of the project; with --meta move process files too and remove emptied folders",
    )

    convert = sub.add_parser(
        "convert", help="Convert UTF-8 SRT / WebVTT to SRT, VTT or plain text"
    )
    convert.add_argument("input", type=Path)
    convert.add_argument("output", type=Path)
    audit = sub.add_parser(
        "check", help="Validate cue timing, compare tracks and report layout warnings"
    )
    audit.add_argument("tracks", nargs="+", type=Path)
    sub.add_parser("languages", help="List all supported language codes")
    studio = sub.add_parser("studio", help="Open the local bilingual subtitle editor")
    studio.add_argument(
        "--media", type=Path, help="Browser-compatible MP4, WebM or audio"
    )
    studio.add_argument(
        "--alignment",
        type=Path,
        help="Optional Local ASR transcript.json for word timing",
    )
    studio.add_argument("--en", type=Path, help="English SRT or WebVTT")
    studio.add_argument("--zh", type=Path, help="Chinese SRT or WebVTT")
    studio.add_argument("--title", help="Project title shown in the editor")
    studio.add_argument("--port", type=int, default=8765)
    return root


def main() -> int:
    cli = parser()
    arguments = sys.argv[1:]
    commands = {
        "run",
        "translate",
        "make",
        "convert",
        "check",
        "languages",
        "studio",
        "deliver",
    }
    if arguments and arguments[0] not in commands and not arguments[0].startswith("-"):
        arguments = ["make", *arguments]
    args = cli.parse_args(arguments)
    try:
        if args.command == "make":
            from .make import process

            if args.audio_track < 0:
                raise SubtitleError("--audio-track must be zero or greater")
            process(args)
        elif args.command == "studio":
            from .studio_server import serve

            serve(args)
        elif args.command == "deliver":
            project = args.project.expanduser().resolve()
            report = deliver_project(
                project,
                args.output or default_delivery(project),
                meta=args.meta,
                video_mode=args.video_mode,
                relocate=args.relocate,
                progress=progress,
            )
            print(report["output"])
        elif args.command == "languages":
            for code, label in LANGUAGES.items():
                print(f"{code}\t{label}")
        elif args.command == "convert":
            fmt = args.output.suffix.lower().removeprefix(".")
            if fmt not in FORMATS or args.input.resolve() == args.output.resolve():
                raise SubtitleError("Choose a different .srt, .vtt or .txt output file")
            atomic_write(args.output, render(read_cues(args.input), fmt))
        elif args.command == "check":
            timeline = None
            for path in args.tracks:
                cues = read_cues(path)
                times = [(cue.start, cue.end) for cue in cues]
                if timeline is not None and times != timeline:
                    raise SubtitleError(f"Time ranges differ in {path}")
                timeline = times
                summary = {label: len(ids) for label, ids in quality(cues).items()}
                print(
                    json.dumps(
                        {"file": str(path), "cues": len(cues), **summary},
                        ensure_ascii=False,
                    )
                )
        else:
            if args.command == "run" and args.audio_track < 0:
                raise SubtitleError("--audio-track must be zero or greater")
            export_tracks(args)
    except KeyboardInterrupt:
        progress(
            "Interrupted. Completed ASR chunks and translation batches remain available."
        )
        return 130
    except (
        SubtitleError,
        OSError,
        ValueError,
        RuntimeError,
        subprocess.CalledProcessError,
    ) as error:
        progress(f"Error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
