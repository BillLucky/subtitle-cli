"""Choose the appropriate subtitle workflow for files and folders."""

import json
from pathlib import Path
from types import SimpleNamespace

from .core import LANGUAGES, SubtitleError, write_json
from .formats import read_cues

MEDIA = {".mp4", ".mkv", ".mov", ".webm", ".mp3", ".m4a", ".wav", ".flac"}
SUBTITLES = {".srt", ".vtt"}


def source_name(path: Path) -> tuple[str, str | None]:
    stem = path.stem
    base, dot, language = stem.rpartition(".")
    if dot and language in LANGUAGES:
        return base, language
    return stem, None


def discover(path: Path) -> list[Path]:
    if path.is_file():
        if path.suffix.lower() not in MEDIA | SUBTITLES:
            raise SubtitleError(f"Unsupported input type: {path}")
        if path.suffix.lower() in MEDIA:
            for suffix in (".en.srt", ".zh.srt", ".en.vtt", ".zh.vtt"):
                sidecar = path.with_name(path.stem + suffix)
                if sidecar.is_file():
                    return [sidecar]
        return [path]
    if not path.is_dir():
        raise SubtitleError(f"Input does not exist: {path}")

    choices = {}
    for candidate in sorted(path.rglob("*")):
        suffix = candidate.suffix.lower()
        if not candidate.is_file() or suffix not in MEDIA | SUBTITLES:
            continue
        base, language = source_name(candidate)
        key = (candidate.parent.relative_to(path), base)
        score = (
            3 if suffix == ".srt" and language in {"en", "zh"}
            else 2 if suffix == ".vtt" and language in {"en", "zh"}
            else 1 if suffix in MEDIA
            else 0
        )
        if key not in choices or score > choices[key][0]:
            choices[key] = (score, candidate)
    return [value[1] for _, value in sorted(choices.items())]


def signature(source: Path, args, language: str) -> list:
    stat = source.stat()
    return [
        str(source),
        stat.st_size,
        stat.st_mtime_ns,
        language,
        args.format,
        sorted(set(args.also)),
        args.context,
        args.asr_model,
        args.aligner,
        args.audio_track,
    ]


def complete(
    directory: Path, name: str, source: Path, args, language: str
) -> bool:
    if args.force:
        return False
    stamp = directory / f"{name}.source.json"
    en = directory / f"{name}.en.srt"
    zh = directory / f"{name}.zh.srt"
    if not (stamp.is_file() and en.is_file() and zh.is_file()):
        return False
    required = {"en", "zh", *args.also}
    if any(
        not (directory / f"{name}.{target}.{fmt}").is_file()
        for target in required
        for fmt in args.format
    ):
        return False
    try:
        if json.loads(stamp.read_text(encoding="utf-8")) != signature(
            source, args, language
        ):
            return False
        english = read_cues(en)
        chinese = read_cues(zh)
        return [(c.start, c.end) for c in english] == [
            (c.start, c.end) for c in chinese
        ]
    except (OSError, ValueError, SubtitleError):
        return False


def process(args) -> None:
    from .cli import export_tracks, progress

    input_path = args.input.expanduser().resolve(strict=True)
    if "srt" not in args.format:
        raise SubtitleError("Automatic processing requires srt in --format")
    files = discover(input_path)
    if not files:
        raise SubtitleError(f"No supported media or subtitle files in {input_path}")
    root = (
        args.output or input_path.parent / f"{input_path.stem}.subtitles"
    ).expanduser().resolve()
    if input_path.is_dir() and (root == input_path or input_path in root.parents):
        raise SubtitleError("Output directory must be outside the input folder")

    for index, source in enumerate(files, 1):
        subtitle = source.suffix.lower() in SUBTITLES
        name, inferred = source_name(source) if subtitle else (source.stem, None)
        language = args.source if args.source != "auto" else inferred
        if subtitle and language is None:
            raise SubtitleError(
                f"Cannot infer language of {source}; pass --source CODE"
            )
        directory = (
            root / source.parent.relative_to(input_path) / name
            if input_path.is_dir()
            else root
        )
        if complete(directory, name, source, args, language or "auto"):
            progress(f"[{index}/{len(files)}] Already complete: {source}")
            continue
        progress(f"[{index}/{len(files)}] Processing: {source}")
        job = SimpleNamespace()
        job.command = "translate" if subtitle else "run"
        job.input = source
        job.output = directory
        job.name = name
        job.format = args.format
        job.also = args.also
        job.config = args.config
        job.context = args.context
        job.source = language or "auto"
        if not subtitle:
            job.asr_model = args.asr_model
            job.aligner = args.aligner
            job.audio_track = args.audio_track
            job.duration = None
            job.replace = []
            job.offline = args.offline
            job.original_only = False
        export_tracks(job)
        write_json(
            directory / f"{name}.source.json",
            signature(source, args, language or "auto"),
        )
