"""Choose the appropriate subtitle workflow for files and folders.

Folder runs use a small two-lane scheduler: a bounded prefetch pool extracts
16 kHz audio for upcoming media jobs (CPU/disk work) while a single heavy lane
runs ASR and translation one job at a time so the GPU is never oversubscribed.
Every job records status.json; a failed job no longer stops the rest of the
folder, and rerunning the same command skips completed pairs and retries failed
or interrupted ones from their saved caches.
"""

from __future__ import annotations

import json
import os
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .asr import ALIGNER, MODEL, audio_cache_path, extract_audio, transcript_cache_path
from .core import LANGUAGES, SubtitleError, write_json
from .formats import read_cues

MEDIA = {".mp4", ".mkv", ".mov", ".webm", ".mp3", ".m4a", ".wav", ".flac"}
SUBTITLES = {".srt", ".vtt"}
MAX_EXTRACT_WORKERS = 8


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_extract_workers() -> int:
    cpus = os.cpu_count() or 2
    return max(2, min(4, cpus // 4))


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


class AudioPrefetcher:
    """Extract upcoming media audio in a bounded worker pool."""

    def __init__(self, workers: int, lookahead: int, progress=print):
        self.workers = workers
        self.lookahead = max(1, lookahead)
        self.progress = progress
        self.pool = (
            ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="subtitle-extract"
            )
            if workers > 0
            else None
        )
        self.futures: dict[int, Future] = {}

    def full(self) -> bool:
        return self.pool is None or len(self.futures) >= self.lookahead

    def submit(
        self,
        key: int,
        media: Path,
        state: Path,
        *,
        audio_track: int,
        duration: float | None = None,
    ) -> None:
        if self.pool is None or key in self.futures:
            return
        self.futures[key] = self.pool.submit(
            extract_audio,
            media,
            state,
            audio_track=audio_track,
            duration=duration,
        )

    def wait(self, key: int) -> None:
        future = self.futures.pop(key, None)
        if future is None:
            return
        try:
            future.result()
        except Exception as error:  # the main lane retries extraction itself
            self.progress(f"Audio prefetch skipped: {error}")

    def close(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True)
        self.futures.clear()


def _job_namespace(job: dict) -> SimpleNamespace:
    args = SimpleNamespace()
    args.command = "translate" if job["subtitle"] else "run"
    args.input = job["source"]
    args.output = job["directory"]
    args.name = job["name"]
    args.format = job["format"]
    args.also = job["also"]
    args.config = job["config"]
    args.context = job["context"]
    args.source = job["language"]
    if not job["subtitle"]:
        args.asr_model = job["asr_model"]
        args.aligner = job["aligner"]
        args.audio_track = job["audio_track"]
        args.duration = None
        args.replace = []
        args.offline = job["offline"]
        args.original_only = False
    return args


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

    extract_workers = getattr(args, "extract_workers", None)
    if extract_workers is None:
        extract_workers = default_extract_workers()
    if (
        type(extract_workers) is not int
        or not 0 <= extract_workers <= MAX_EXTRACT_WORKERS
    ):
        raise SubtitleError(
            f"--extract-workers must be an integer from 0 to {MAX_EXTRACT_WORKERS}"
        )

    jobs = []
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
        jobs.append(
            {
                "index": index,
                "source": source,
                "subtitle": subtitle,
                "name": name,
                "language": language or "auto",
                "directory": directory,
                "format": args.format,
                "also": args.also,
                "config": args.config,
                "context": args.context,
                "offline": args.offline,
                "asr_model": getattr(args, "asr_model", MODEL),
                "aligner": getattr(args, "aligner", ALIGNER),
                "audio_track": getattr(args, "audio_track", 0),
            }
        )

    previous: dict[int, dict] = {}
    for job in jobs:
        status_path = job["directory"] / "status.json"
        if status_path.is_file():
            try:
                previous[job["index"]] = json.loads(
                    status_path.read_text(encoding="utf-8")
                )
            except (OSError, ValueError):
                pass
        job["done"] = complete(
            job["directory"], job["name"], job["source"], args, job["language"]
        )

    pending_jobs = [job for job in jobs if not job["done"]]
    retried = [
        job["name"]
        for job in pending_jobs
        if previous.get(job["index"], {}).get("state")
        in {"failed", "running", "interrupted"}
    ]
    progress(
        f"Batch plan: {len(jobs)} jobs, {len(jobs) - len(pending_jobs)} complete, "
        f"{len(pending_jobs)} to process"
        + (f" ({len(retried)} resumed from a previous failure or stop)" if retried else "")
    )
    if retried:
        progress("Resuming: " + ", ".join(retried))

    def needs_audio(job: dict) -> bool:
        if job["subtitle"]:
            return False
        try:
            state = job["directory"] / ".state"
            transcript = transcript_cache_path(
                state,
                job["source"],
                source=None if job["language"] == "auto" else job["language"],
                model=job["asr_model"],
                aligner=job["aligner"],
                context=job["context"],
                audio_track=job["audio_track"],
                duration=None,
                offline=job["offline"],
            )
            if transcript.is_file():
                return False
            cached = audio_cache_path(
                state, job["source"], audio_track=job["audio_track"]
            )
            return not cached.is_file()
        except Exception:
            return False

    prefetcher = AudioPrefetcher(
        extract_workers, extract_workers + 1, progress=progress
    )
    prefetch_cursor = 0
    interrupted = False
    failures: list[dict] = []
    states: dict[int, str] = {
        job["index"]: "complete" for job in jobs if job["done"]
    }
    try:
        for job in jobs:
            index = job["index"]
            if job["done"]:
                progress(
                    f"[{index}/{len(jobs)}] Already complete: {job['source']}"
                )
                continue

            while prefetch_cursor < len(pending_jobs) and not prefetcher.full():
                upcoming = pending_jobs[prefetch_cursor]
                prefetch_cursor += 1
                if needs_audio(upcoming):
                    prefetcher.submit(
                        upcoming["index"],
                        upcoming["source"],
                        upcoming["directory"] / ".state",
                        audio_track=upcoming["audio_track"],
                    )

            prefetcher.wait(index)
            status_path = job["directory"] / "status.json"
            started = _now()
            progress(f"[{index}/{len(jobs)}] Processing: {job['source']}")
            write_json(
                status_path,
                {
                    "state": "running",
                    "started": started,
                    "input": str(job["source"]),
                    "output": str(job["directory"]),
                },
            )
            states[index] = "running"
            try:
                export_tracks(_job_namespace(job))
                write_json(
                    job["directory"] / f"{job['name']}.source.json",
                    signature(job["source"], args, job["language"]),
                )
            except KeyboardInterrupt:
                write_json(
                    status_path,
                    {
                        "state": "interrupted",
                        "started": started,
                        "finished": _now(),
                        "input": str(job["source"]),
                        "output": str(job["directory"]),
                        "error": "Interrupted",
                    },
                )
                states[index] = "interrupted"
                interrupted = True
                raise
            except Exception as error:
                message = str(error)
                write_json(
                    status_path,
                    {
                        "state": "failed",
                        "started": started,
                        "finished": _now(),
                        "input": str(job["source"]),
                        "output": str(job["directory"]),
                        "error": message,
                    },
                )
                states[index] = "failed"
                failures.append(
                    {
                        "index": index,
                        "name": job["name"],
                        "input": str(job["source"]),
                        "output": str(job["directory"]),
                        "error": message,
                    }
                )
                progress(
                    f"[{index}/{len(jobs)}] Failed: {job['source']}: {message}"
                )
                continue
            write_json(
                status_path,
                {
                    "state": "complete",
                    "started": started,
                    "finished": _now(),
                    "input": str(job["source"]),
                    "output": str(job["directory"]),
                },
            )
            states[index] = "complete"
    finally:
        prefetcher.close()
        summary = {
            "updated": _now(),
            "total": len(jobs),
            "complete": sum(1 for state in states.values() if state == "complete"),
            "failed": len(failures),
            "pending": len(jobs) - len(states),
            "interrupted": interrupted,
            "failures": failures,
            "jobs": [
                {
                    "index": job["index"],
                    "name": job["name"],
                    "input": str(job["source"]),
                    "output": str(job["directory"]),
                    "state": states.get(job["index"], "pending"),
                }
                for job in jobs
            ],
        }
        try:
            root.mkdir(parents=True, exist_ok=True)
            write_json(root / "batch-status.json", summary)
        except OSError:
            pass
        progress(
            f"Batch summary: {summary['complete']}/{len(jobs)} complete, "
            f"{summary['failed']} failed, {summary['pending']} pending"
        )
        if failures:
            names = ", ".join(item["name"] for item in failures[:5])
            if len(failures) > 5:
                names += f", … (+{len(failures) - 5})"
            progress(
                "Failed jobs: "
                + names
                + f". See {root / 'batch-status.json'}; rerun the same command to resume."
            )

    if failures:
        names = ", ".join(item["name"] for item in failures[:3])
        if len(failures) > 3:
            names += f" (+{len(failures) - 3} more)"
        raise SubtitleError(
            f"{len(failures)} job(s) failed: {names}. "
            f"Inspect {root / 'batch-status.json'} and rerun the same command to resume."
        )
