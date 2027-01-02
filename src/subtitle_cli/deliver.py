"""Assemble a clean playback folder from a subtitle project.

``make`` keeps subtitle tracks, QA metadata, status files and caches in
per-title folders.  Players and media servers expect a different shape: the
video and its language-tagged subtitles live in one folder and share one stem
(``Name.mp4``, ``Name.en.srt``, ``Name.zh.srt``).  ``deliver`` builds that
clean folder and can move every JSON, status file and cache into a separate
process folder so the playback folder only holds deliverables.
"""

from __future__ import annotations

import errno
import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .core import LANGUAGES, MEDIA, SubtitleError, write_json

VIDEO_MODES = ("link", "copy", "move", "none")
SUBTITLE_FORMATS = ("srt", "vtt")
LINK_FALLBACK_ERRNOS = {
    errno.EXDEV,
    errno.EPERM,
    errno.EACCES,
    errno.EMLINK,
    errno.ENOSYS,
    getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
    errno.EOPNOTSUPP,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def overlaps(first: Path, second: Path) -> bool:
    """Return True when two folders are equal or one contains the other."""
    return first == second or first in second.parents or second in first.parents


def default_delivery(project: Path) -> Path:
    name = project.name
    if name.endswith(".subtitles"):
        name = name[: -len(".subtitles")]
    return project.with_name(name + ".delivery")


@dataclass
class SubtitleFile:
    language: str
    fmt: str
    path: Path


@dataclass
class Title:
    directory: Path
    name: str
    subtitles: list[SubtitleFile]
    base: str
    source: Path | None
    recorded: str | None


@dataclass
class TitlePlan:
    title: Title
    video_destination: Path | None
    subtitles: list[tuple[SubtitleFile, Path]] = field(default_factory=list)


def parse_subtitle_name(filename: str) -> tuple[str, str, str] | None:
    parts = filename.split(".")
    if (
        len(parts) < 3
        or parts[-2] not in LANGUAGES
        or parts[-1] not in SUBTITLE_FORMATS
    ):
        return None
    name = ".".join(parts[:-2])
    return (name, parts[-2], parts[-1]) if name else None


def _names_in(directory: Path) -> list[str]:
    names: list[str] = []
    for path in sorted(directory.iterdir()):
        if not path.is_file():
            continue
        name = None
        if path.name.endswith(".source.json"):
            name = path.name[: -len(".source.json")]
        elif path.name.endswith(".qa.json"):
            name = path.name[: -len(".qa.json")]
        else:
            parsed = parse_subtitle_name(path.name)
            if parsed is not None:
                name = parsed[0]
        if name and name not in names:
            names.append(name)
    return names


def _subtitle_files(directory: Path, name: str) -> list[SubtitleFile]:
    prefix = name + "."
    found = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or not path.name.startswith(prefix):
            continue
        language, dot, fmt = path.name[len(prefix) :].partition(".")
        if dot and language in LANGUAGES and fmt in SUBTITLE_FORMATS:
            found.append(SubtitleFile(language, fmt, path))
    return found


def _batch_inputs(root: Path) -> dict[str, str]:
    try:
        data = json.loads((root / "batch-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    result = {}
    for job in jobs:
        if not isinstance(job, dict):
            continue
        output, source = job.get("output"), job.get("input")
        if isinstance(output, str) and isinstance(source, str):
            result[str(Path(output).expanduser().resolve())] = source
    return result


def _recorded_source(
    directory: Path, name: str, batch_inputs: dict[str, str]
) -> str | None:
    candidate = None
    try:
        data = json.loads(
            (directory / f"{name}.source.json").read_text(encoding="utf-8")
        )
        if isinstance(data, list) and data and isinstance(data[0], str):
            candidate = data[0]
    except (OSError, ValueError):
        candidate = None
    if candidate is None:
        candidate = batch_inputs.get(str(directory.resolve()))
    if candidate is None or Path(candidate).suffix.lower() not in MEDIA:
        return None
    return candidate


def discover(root: Path) -> list[Title]:
    batch = _batch_inputs(root)
    directories = [root, *sorted(path for path in root.rglob("*") if path.is_dir())]
    titles: list[Title] = []
    seen: set[Path] = set()
    for directory in directories:
        relative = directory.relative_to(root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if directory in seen:
            continue
        seen.add(directory)
        for name in _names_in(directory):
            subtitles = _subtitle_files(directory, name)
            if not subtitles:
                continue
            recorded = _recorded_source(directory, name, batch)
            source = None
            if recorded is not None:
                candidate = Path(recorded).expanduser()
                if candidate.is_file():
                    source = candidate.resolve()
            base = Path(recorded).stem if recorded else name
            titles.append(
                Title(
                    directory=directory,
                    name=name,
                    subtitles=subtitles,
                    base=base,
                    source=source,
                    recorded=recorded,
                )
            )
    return titles


def _plan(root: Path, output: Path, titles: list[Title]) -> list[TitlePlan]:
    plans: list[TitlePlan] = []
    claimed: dict[Path, str] = {}
    for title in titles:
        folder = output / title.directory.relative_to(root).parent
        subtitles = []
        for subtitle in title.subtitles:
            destination = folder / f"{title.base}.{subtitle.language}.{subtitle.fmt}"
            key = destination.resolve()
            if key in claimed:
                raise SubtitleError(
                    f"Delivery path collision: {destination} is used by "
                    f"{claimed[key]} and {title.name}"
                )
            claimed[key] = f"{title.name} ({subtitle.language})"
            subtitles.append((subtitle, destination))
        video_destination = None
        if title.recorded:
            video_destination = folder / Path(title.recorded).name
            key = video_destination.resolve()
            if key in claimed:
                raise SubtitleError(
                    f"Delivery path collision: {video_destination} is used by "
                    f"{claimed[key]} and {title.name} (video)"
                )
            claimed[key] = f"{title.name} (video)"
        plans.append(TitlePlan(title, video_destination, subtitles))
    return plans


def _replace_with_temp(destination: Path, build) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".deliver-", dir=destination.parent)
    os.close(handle)
    temp = Path(name)
    temp.unlink(missing_ok=True)
    try:
        build(temp)
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def _copy_file(source: Path, destination: Path) -> None:
    _replace_with_temp(destination, lambda temp: shutil.copy2(source, temp))


def _move_file(source: Path, destination: Path) -> None:
    if source.resolve() == destination.resolve():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, destination)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        _replace_with_temp(destination, lambda temp: shutil.copy2(source, temp))
        source.unlink()


def _link_video(source: Path, destination: Path) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        try:
            if os.path.samefile(source, destination):
                return "linked"
        except OSError:
            pass
    linked = True

    def build(temp: Path) -> None:
        nonlocal linked
        try:
            os.link(source, temp)
        except OSError as error:
            if error.errno not in LINK_FALLBACK_ERRNOS:
                raise
            linked = False
            os.symlink(source, temp)

    _replace_with_temp(destination, build)
    return "linked" if linked else "symlinked"


def _copy_video(source: Path, destination: Path) -> str:
    if destination.is_file() and not destination.is_symlink():
        try:
            current, existing = source.stat(), destination.stat()
            if (
                current.st_size == existing.st_size
                and current.st_mtime_ns == existing.st_mtime_ns
            ):
                return "copied"
        except OSError:
            pass
    _replace_with_temp(destination, lambda temp: shutil.copy2(source, temp))
    return "copied"


def _move_video(source: Path, destination: Path) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        try:
            same = os.path.samefile(source, destination)
        except OSError:
            same = False
        if not same:
            raise SubtitleError(f"refusing to overwrite existing video: {destination}")
        if source.resolve() != destination.resolve():
            source.unlink()
        return "moved"
    try:
        os.replace(source, destination)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        part = destination.with_name(f".{destination.name}.part")
        try:
            shutil.copy2(source, part)
            os.replace(part, destination)
        finally:
            part.unlink(missing_ok=True)
        source.unlink()
    return "moved"


def _place_video(
    source: Path | None,
    recorded: str | None,
    destination: Path | None,
    mode: str,
) -> str:
    if mode == "none" or destination is None:
        return "not placed"
    if source is None:
        if destination.is_file():
            return "already present"
        raise SubtitleError(f"video source not found: {recorded or 'not recorded'}")
    if source.resolve() == destination.resolve():
        return "in place"
    if mode == "link":
        return _link_video(source, destination)
    if mode == "copy":
        return _copy_video(source, destination)
    if mode == "move":
        return _move_video(source, destination)
    raise SubtitleError(f"Unknown video mode: {mode}")


def _move_entry(source: Path, destination: Path) -> None:
    if source.is_dir() and not source.is_symlink():
        if destination.exists() and not destination.is_dir():
            destination.unlink()
        destination.mkdir(parents=True, exist_ok=True)
        for child in sorted(source.iterdir()):
            _move_entry(child, destination / child.name)
        source.rmdir()
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_dir() and not destination.is_symlink():
        raise SubtitleError(f"Metadata destination is a folder: {destination}")
    if destination.exists() or destination.is_symlink():
        destination.unlink()
    shutil.move(str(source), str(destination))


def place_video(source: Path, destination: Path, mode: str = "link") -> str:
    """Place one source video next to its subtitles without touching the project layout."""
    if mode == "none":
        return "not placed"
    if mode not in VIDEO_MODES:
        raise SubtitleError("Video mode must be one of: " + ", ".join(VIDEO_MODES))
    source = Path(source).resolve()
    destination = Path(destination)
    return _place_video(source, str(source), destination, mode)


def _deliverable_name(name: str) -> bool:
    return parse_subtitle_name(name) is not None or Path(name).suffix.lower() in MEDIA


def is_legacy_layout(root: Path) -> bool:
    """Return True when *root* still contains JSON/state files from the old workspace layout."""
    if not root.is_dir():
        return False
    for path in root.rglob("*"):
        if path.name == ".state" and path.is_dir():
            return True
        if path.is_file() and (
            path.name.endswith((".qa.json", ".source.json"))
            or path.name in {"batch-status.json", "status.json"}
        ):
            return True
    return False


def migrate_legacy(
    root: Path,
    process_root: Path,
    *,
    batch: bool,
    video_mode: str = "link",
    progress=print,
) -> bool:
    """Upgrade a pre-0.8 workspace in place to a clean delivery folder plus process folder."""
    if not is_legacy_layout(root):
        return False
    progress(f"Upgrading older project layout: {root}")
    titles = discover(root)
    process_root.mkdir(parents=True, exist_ok=True)
    for title in titles:
        relative = title.directory.relative_to(root)
        delivery_dir = root / relative.parent
        for subtitle in title.subtitles:
            _move_file(
                subtitle.path,
                delivery_dir / f"{title.base}.{subtitle.language}.{subtitle.fmt}",
            )
        metadata_dir = process_root / relative if batch else process_root
        if title.directory != root:
            for entry in sorted(title.directory.iterdir()):
                _move_entry(entry, metadata_dir / entry.name)
            try:
                title.directory.rmdir()
            except OSError:
                pass
        else:
            for entry in sorted(title.directory.iterdir()):
                if _deliverable_name(entry.name):
                    continue
                _move_entry(entry, metadata_dir / entry.name)
        if title.recorded is not None and video_mode != "none":
            destination = delivery_dir / Path(title.recorded).name
            try:
                _place_video(title.source, title.recorded, destination, video_mode)
            except (OSError, SubtitleError) as error:
                progress(f"Upgrade note: {title.base}: video: {error}")

    for directory in sorted(
        (item for item in root.rglob("*") if item.is_dir()),
        key=lambda item: len(item.parts),
        reverse=True,
    ):
        if any(part.startswith(".") for part in directory.relative_to(root).parts):
            _move_entry(directory, process_root / directory.relative_to(root))
            continue
        entries = list(directory.iterdir())
        if not entries:
            try:
                directory.rmdir()
            except OSError:
                pass
            continue
        if not any(
            (path.is_file() or path.is_symlink()) and _deliverable_name(path.name)
            for path in directory.rglob("*")
        ):
            _move_entry(directory, process_root / directory.relative_to(root))

    for entry in sorted(root.iterdir()):
        if _deliverable_name(entry.name):
            continue
        if entry.is_dir() and not entry.is_symlink():
            continue
        _move_entry(entry, process_root / entry.name)
    progress(f"Upgraded: delivery {root}, process {process_root}")
    return True


def _move_metadata(
    root: Path,
    process: Path,
    directories: list[Path],
    keep: list[Path],
) -> None:
    process.mkdir(parents=True, exist_ok=True)
    for directory in sorted(
        set(directories), key=lambda item: len(item.parts), reverse=True
    ):
        if directory == root or not directory.exists():
            continue
        relative = directory.relative_to(root)
        for entry in sorted(directory.iterdir()):
            _move_entry(entry, process / relative / entry.name)
        try:
            directory.rmdir()
        except OSError:
            pass
    if not root.exists():
        return
    for directory in sorted(
        (item for item in root.rglob("*") if item.is_dir()),
        key=lambda item: len(item.parts),
        reverse=True,
    ):
        try:
            directory.rmdir()
        except OSError:
            pass
    for entry in sorted(root.iterdir()):
        if any(entry == held or entry in held.parents for held in keep):
            continue
        _move_entry(entry, process / entry.name)
    try:
        root.rmdir()
    except OSError:
        pass


def deliver_project(
    project: Path,
    output: Path | None = None,
    *,
    process: Path | None = None,
    video_mode: str = "link",
    relocate: bool = False,
    progress=print,
) -> dict:
    """Build a clean delivery folder; optionally relocate process files."""
    root = Path(project).expanduser().resolve()
    if not root.is_dir():
        raise SubtitleError(f"Project folder does not exist: {root}")
    if not is_legacy_layout(root):
        raise SubtitleError(
            f"Nothing to deliver in {root}: no QA/state project files found "
            "(folders produced by this version are already ready to play)"
        )
    if video_mode not in VIDEO_MODES:
        raise SubtitleError(
            "Video mode must be one of: " + ", ".join(VIDEO_MODES)
        )
    if process is not None and not relocate:
        raise SubtitleError("--process requires --relocate")
    output = (
        Path(output).expanduser().resolve()
        if output is not None
        else default_delivery(root).resolve()
    )
    if overlaps(root, output):
        raise SubtitleError("Delivery folder must be outside the project folder")
    process_path = None
    if process is not None:
        process_path = Path(process).expanduser().resolve()
        if overlaps(root, process_path):
            raise SubtitleError("Process folder must be outside the project folder")
        if overlaps(output, process_path):
            raise SubtitleError("Process folder must differ from the delivery folder")

    titles = discover(root)
    if not titles:
        raise SubtitleError(f"No subtitle tracks found in {root}")
    plans = _plan(root, output, titles)
    progress(
        f"Deliver: {len(titles)} title(s) -> {output} (video mode: {video_mode})"
    )

    results: list[dict] = []
    failures: list[dict] = []
    processed: list[Path] = []
    for plan in plans:
        title = plan.title
        entry = {
            "name": title.name,
            "base": title.base,
            "source": str(title.source) if title.source else title.recorded,
            "video": "not placed",
            "subtitles": [],
        }
        error = None
        subtitles_ok = True
        try:
            for subtitle, destination in plan.subtitles:
                if relocate:
                    _move_file(subtitle.path, destination)
                else:
                    _copy_file(subtitle.path, destination)
                entry["subtitles"].append(str(destination))
        except Exception as exc:  # keep other titles moving
            subtitles_ok = False
            error = f"subtitle: {exc}"
        if subtitles_ok:
            processed.append(title.directory)
            try:
                entry["video"] = _place_video(
                    title.source,
                    title.recorded,
                    plan.video_destination,
                    video_mode,
                )
            except Exception as exc:
                error = f"video: {exc}"
        if error is not None:
            entry["error"] = error
            failures.append(entry)
            progress(f"Deliver issue: {title.base}: {error}")
        else:
            progress(
                f"Delivered: {title.base} (video: {entry['video']}, "
                f"{len(entry['subtitles'])} subtitle file(s))"
            )
        results.append(entry)

    if relocate:
        if process_path is not None:
            unresolved = [
                title.directory
                for title in titles
                if title.directory not in set(processed)
            ]
            _move_metadata(root, process_path, processed, unresolved)
        else:
            for directory in sorted(
                (path for path in root.rglob("*") if path.is_dir()),
                key=lambda item: len(item.parts),
                reverse=True,
            ):
                try:
                    directory.rmdir()
                except OSError:
                    pass

    leftover: list[str] = []
    if root.exists():
        leftover = sorted(str(path.relative_to(root)) for path in root.iterdir())
    report = {
        "updated": _now(),
        "project": str(root),
        "output": str(output),
        "process": str(process_path) if process_path is not None else None,
        "video_mode": video_mode,
        "relocate": relocate,
        "titles": results,
        "failures": [entry["name"] for entry in failures],
        "project_removed": not root.exists(),
        "leftover": leftover,
    }
    report_dir = process_path if process_path is not None else (root if root.exists() else None)
    if report_dir is not None:
        write_json(report_dir / "delivery.json", report)

    subtitle_count = sum(len(entry["subtitles"]) for entry in results)
    placed = sum(
        1
        for entry in results
        if entry["video"]
        in {"in place", "linked", "symlinked", "copied", "moved", "already present"}
    )
    progress(
        f"Delivery summary: {len(results) - len(failures)}/{len(results)} title(s), "
        f"{placed} video(s), {subtitle_count} subtitle file(s)"
    )
    progress(f"Delivery folder: {output}")
    if process_path is not None:
        progress(f"Process folder: {process_path}")
    if root.exists() and relocate:
        progress(
            f"Project folder kept ({len(leftover)} item(s) left): {root}"
        )
    if failures:
        names = ", ".join(entry["name"] for entry in failures[:5])
        if len(failures) > 5:
            names += f", … (+{len(failures) - 5})"
        raise SubtitleError(
            f"{len(failures)} title(s) could not be delivered completely: {names}"
        )
    return report
