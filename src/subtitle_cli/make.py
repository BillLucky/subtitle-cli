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
import re
import signal
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .asr import ALIGNER, MODEL, audio_cache_path, extract_audio, transcript_cache_path
from .core import (
    LANGUAGES,
    MEDIA,
    SUBTITLES,
    SubtitleError,
    atomic_write,
    write_json,
)
from .deliver import is_legacy_layout, migrate_legacy, overlaps, place_video
from .formats import read_cues

MAX_EXTRACT_WORKERS = 8


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def _cue_count(job: dict) -> int | None:
    try:
        return len(read_cues(job["delivery"] / f"{job['name']}.en.srt"))
    except (OSError, SubtitleError, ValueError):
        return None


ASR_PROGRESS = re.compile(r"^ASR \d+: [\d.]+–([\d.]+)s / ([\d.]+)s")
TRANSLATION_PROGRESS = re.compile(r"^Translation \S+→\S+: (\d+)/(\d+) cues")


def stage_progress(message: str) -> dict | None:
    """Translate a progress line into the stage fields stored in status.json."""
    if match := ASR_PROGRESS.match(message):
        return {
            "stage": "asr",
            "value": float(match.group(1)),
            "total": float(match.group(2)),
            "unit": "seconds",
        }
    if match := TRANSLATION_PROGRESS.match(message):
        return {
            "stage": "translate",
            "value": int(match.group(1)),
            "total": int(match.group(2)),
            "unit": "cues",
        }
    if message.startswith("Segmenting "):
        return {"stage": "segment"}
    if message.startswith("FFmpeg:"):
        return {"stage": "extract"}
    return None


def _raise_interrupt(_signum, _frame):
    raise KeyboardInterrupt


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
    directory: Path,
    name: str,
    source: Path,
    args,
    language: str,
    delivery: Path,
) -> bool:
    if args.force:
        return False
    stamp = directory / f"{name}.source.json"
    en = delivery / f"{name}.en.srt"
    zh = delivery / f"{name}.zh.srt"
    if not (stamp.is_file() and en.is_file() and zh.is_file()):
        return False
    required = {"en", "zh", *args.also}
    if any(
        not (delivery / f"{name}.{target}.{fmt}").is_file()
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
    args.emit = job.get("emit")
    args.input = job["source"]
    args.output = job["delivery"]
    args.process = job["directory"]
    args.place_video = False
    args.video_mode = "none"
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


def _qa(job: dict) -> dict:
    path = job["directory"] / f"{job['name']}.qa.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def write_markdown_report(root: Path, summary: dict, jobs: list[dict]) -> Path | None:
    """Write a review summary for a folder run; ignore read-only output roots."""
    rows = [
        "# Subtitle batch report",
        "",
        f"- Updated: {summary['updated']}",
        f"- Jobs: {summary['total']} · complete {summary['complete']} · "
        f"failed {summary['failed']} · pending {summary['pending']}",
        "",
        "| # | Job | State | Time | Cues | en fast | en brief | zh fast | zh brief | Untranslated | Notes |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    entries = {entry["index"]: entry for entry in summary["jobs"]}
    for job in jobs:
        entry = entries.get(job["index"], {})
        qa = _qa(job)
        tracks = qa.get("tracks", {}) if isinstance(qa.get("tracks"), dict) else {}
        en = tracks.get("en", {})
        zh = tracks.get("zh", {})
        notes = []
        if entry.get("error"):
            notes.append(f"error: {entry['error']}")
        if qa.get("untranslated"):
            notes.append(f"{len(qa['untranslated'])} cue(s) kept in source language")
        line = [
            str(job["index"]),
            _cell(job["name"]),
            str(entry.get("state", "pending")),
            _duration(entry.get("seconds", 0)) if "seconds" in entry else "",
            str(qa.get("cues_per_track", entry.get("cues", ""))),
            str(len(en.get("fast", []))) if en else "",
            str(len(en.get("brief", []))) if en else "",
            str(len(zh.get("fast", []))) if zh else "",
            str(len(zh.get("brief", []))) if zh else "",
            str(len(qa.get("untranslated", []))) if qa else "",
            _cell("; ".join(notes)),
        ]
        rows.append("| " + " | ".join(line) + " |")
    rows += [
        "",
        "`fast` = reading speed above 24 display columns per second; "
        "`brief` = displayed under 0.83s. Review these cues in Subtitle Studio. "
        "Full machine-readable state lives in `batch-status.json`.",
        "",
    ]
    path = root / "batch-report.md"
    try:
        root.mkdir(parents=True, exist_ok=True)
        atomic_write(path, "\n".join(rows))
    except OSError:
        return None
    return path


def process(args) -> None:
    from .cli import export_tracks, progress

    input_path = args.input.expanduser().resolve(strict=True)
    if "srt" not in args.format:
        raise SubtitleError("Automatic processing requires srt in --format")
    files = discover(input_path)
    if not files:
        raise SubtitleError(f"No supported media or subtitle files in {input_path}")
    batch = input_path.is_dir()
    root = (
        args.output or input_path.parent / f"{input_path.stem}.subtitles"
    ).expanduser().resolve()
    if batch and (root == input_path or input_path in root.parents):
        raise SubtitleError("Output folder must be outside the input folder")
    process_arg = getattr(args, "process", None)
    process_root = (
        Path(process_arg).expanduser().resolve()
        if process_arg
        else root.with_name(root.name + ".process")
    )
    if batch and (process_root == input_path or input_path in process_root.parents):
        raise SubtitleError("Process folder must be outside the input folder")
    if overlaps(root, process_root):
        raise SubtitleError("Process folder must be outside the output folder")
    if root.exists() and not root.is_dir():
        raise SubtitleError(f"Output path is not a folder: {root}")
    if process_root.exists() and not process_root.is_dir():
        raise SubtitleError(f"Process path is not a folder: {process_root}")

    video_mode = getattr(args, "video_mode", None) or "link"
    if video_mode not in {"link", "copy", "none"}:
        raise SubtitleError(
            "make uses --video-mode link, copy or none; "
            "run `subtitle deliver --video-mode move` after the batch to relocate originals"
        )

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

    if is_legacy_layout(root):
        migrate_legacy(
            root,
            process_root,
            batch=batch,
            video_mode=video_mode,
            progress=progress,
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
        relative = source.parent.relative_to(input_path) if batch else Path()
        delivery = (root / relative) if batch else root
        directory = (process_root / relative / name) if batch else process_root
        video_source = None
        if subtitle:
            for extension in sorted(MEDIA):
                candidate = source.parent / f"{name}{extension}"
                if candidate.is_file():
                    video_source = candidate
                    break
        else:
            video_source = source
        jobs.append(
            {
                "index": index,
                "source": source,
                "subtitle": subtitle,
                "name": name,
                "language": language or "auto",
                "directory": directory,
                "delivery": delivery,
                "video_source": video_source,
                "video_mode": video_mode,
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
            job["directory"],
            job["name"],
            job["source"],
            args,
            job["language"],
            job["delivery"],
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
    progress(f"Output: {root}")
    progress(f"Process: {process_root}")
    if retried:
        progress("Resuming: " + ", ".join(retried))

    records: dict[int, dict] = {}
    for job in jobs:
        if job["done"]:
            record = {"state": "complete"}
            kept = previous.get(job["index"], {})
            for key in ("started", "finished", "seconds", "cues", "video"):
                if key in kept:
                    record[key] = kept[key]
            records[job["index"]] = record

    failures: list[dict] = []

    def summarize() -> dict:
        states = []
        entries = []
        for job in jobs:
            record = records.get(job["index"], {})
            state = record.get("state", "pending")
            states.append(state)
            entry = {
                "index": job["index"],
                "name": job["name"],
                "input": str(job["source"]),
                "output": str(job["delivery"]),
                "process": str(job["directory"]),
                "state": state,
            }
            for key in (
                "started",
                "finished",
                "seconds",
                "cues",
                "video",
                "error",
                "stage",
                "value",
                "total",
                "unit",
            ):
                if key in record:
                    entry[key] = record[key]
            entries.append(entry)
        return {
            "updated": _now(),
            "total": len(jobs),
            "complete": states.count("complete"),
            "failed": states.count("failed"),
            "running": states.count("running"),
            "pending": states.count("pending"),
            "interrupted": "interrupted" in states,
            "output": str(root),
            "process": str(process_root),
            "failures": failures,
            "jobs": entries,
        }

    def save_summary() -> dict:
        summary = summarize()
        try:
            process_root.mkdir(parents=True, exist_ok=True)
            write_json(process_root / "batch-status.json", summary)
        except OSError:
            pass
        return summary

    save_summary()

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

    try:
        previous_term = signal.signal(signal.SIGTERM, _raise_interrupt)
    except (ValueError, OSError):
        previous_term = None

    prefetcher = AudioPrefetcher(
        extract_workers, extract_workers + 1, progress=progress
    )
    prefetch_cursor = 0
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
            clock = time.monotonic()
            progress(f"[{index}/{len(jobs)}] Processing: {job['source']}")
            record = {
                "state": "running",
                "started": started,
                "input": str(job["source"]),
                "output": str(job["delivery"]),
                "process": str(job["directory"]),
            }
            write_json(status_path, record)
            records[index] = record
            save_summary()

            def report(message: str) -> None:
                progress(message)
                update = stage_progress(message)
                if update is None:
                    return
                record.update(update)
                write_json(status_path, record)
                records[index] = record
                save_summary()

            job["emit"] = report
            video_action = "not placed"
            try:
                export_tracks(_job_namespace(job))
                if job["video_source"] is not None and video_mode != "none":
                    video_action = place_video(
                        job["video_source"],
                        job["delivery"] / job["video_source"].name,
                        video_mode,
                    )
                write_json(
                    job["directory"] / f"{job['name']}.source.json",
                    signature(job["source"], args, job["language"]),
                )
            except KeyboardInterrupt:
                elapsed = round(time.monotonic() - clock, 1)
                record = {
                    "state": "interrupted",
                    "started": started,
                    "finished": _now(),
                    "seconds": elapsed,
                    "input": str(job["source"]),
                    "output": str(job["delivery"]),
                    "process": str(job["directory"]),
                    "error": "Interrupted",
                }
                write_json(status_path, record)
                records[index] = record
                save_summary()
                raise
            except Exception as error:
                message = str(error)
                elapsed = round(time.monotonic() - clock, 1)
                record = {
                    "state": "failed",
                    "started": started,
                    "finished": _now(),
                    "seconds": elapsed,
                    "input": str(job["source"]),
                    "output": str(job["delivery"]),
                    "process": str(job["directory"]),
                    "error": message,
                }
                write_json(status_path, record)
                records[index] = record
                failures.append(
                    {
                        "index": index,
                        "name": job["name"],
                        "input": str(job["source"]),
                        "output": str(job["delivery"]),
                        "process": str(job["directory"]),
                        "error": message,
                    }
                )
                save_summary()
                progress(
                    f"[{index}/{len(jobs)}] Failed: {job['source']}: {message} "
                    f"({_duration(elapsed)})"
                )
                continue
            elapsed = round(time.monotonic() - clock, 1)
            cues = _cue_count(job)
            record = {
                "state": "complete",
                "started": started,
                "finished": _now(),
                "seconds": elapsed,
                "input": str(job["source"]),
                "output": str(job["delivery"]),
                "process": str(job["directory"]),
                "video": video_action,
            }
            if video_mode != "none" and job["video_source"] is not None:
                progress_video = f", video {video_action}"
            else:
                progress_video = ""
            if cues is not None:
                record["cues"] = cues
            write_json(status_path, record)
            records[index] = record
            save_summary()
            detail = (
                f"{cues} {'cue' if cues == 1 else 'cues'}, "
                if cues is not None
                else ""
            )
            progress(
                f"[{index}/{len(jobs)}] Complete: {job['source']} "
                f"({detail}{_duration(elapsed)}{progress_video})"
            )
    finally:
        prefetcher.close()
        if previous_term is not None:
            try:
                signal.signal(signal.SIGTERM, previous_term)
            except (ValueError, OSError):
                pass
        summary = save_summary()
        if batch:
            report_path = write_markdown_report(process_root, summary, jobs)
            if report_path is not None:
                progress(f"Report: {report_path}")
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
                + f". See {process_root / 'batch-status.json'}; rerun the same command to resume."
            )

    if failures:
        names = ", ".join(item["name"] for item in failures[:3])
        if len(failures) > 3:
            names += f" (+{len(failures) - 3} more)"
        raise SubtitleError(
            f"{len(failures)} job(s) failed: {names}. "
            f"Inspect {process_root / 'batch-status.json'} and rerun the same command to resume."
        )
