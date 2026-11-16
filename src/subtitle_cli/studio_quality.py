"""Quality rules shared by the Studio review and export flows."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .core import SubtitleError
from .layout import LINE_WIDTH, MAX_DURATION, display_width, flatten_caption, wrap

MAX_CUES = 50_000
MAX_TIME = 2**53 - 1
MAX_LINES = 2
TRACKS = {"en": "English", "zh": "Chinese"}


@dataclass(frozen=True)
class DeliveryProfile:
    """Milliseconds for timing, display columns for width and reading speed."""

    columns: dict[str, int]
    min_duration: int
    max_duration: int
    reading_speed: dict[str, int]


PROFILES = {
    "general": DeliveryProfile(
        columns={"en": LINE_WIDTH, "zh": LINE_WIDTH},
        min_duration=830,
        max_duration=MAX_DURATION,
        reading_speed={"en": 24, "zh": 24},
    ),
    "studio": DeliveryProfile(
        columns={"en": 42, "zh": 32},
        min_duration=1000,
        max_duration=6000,
        reading_speed={"en": 20, "zh": 18},
    ),
}


def delivery_profile(name: str) -> DeliveryProfile:
    if not isinstance(name, str) or name not in PROFILES:
        raise SubtitleError("Choose the Standard or Studio delivery profile.")
    return PROFILES[name]


def check_row(row: dict) -> None:
    if (
        not isinstance(row, dict)
        or any(
            type(row.get(key)) is not int or abs(row[key]) > MAX_TIME
            for key in ("start", "end")
        )
        or any(not isinstance(row.get(lang), str) for lang in TRACKS)
    ):
        raise SubtitleError("A cue contains invalid text or timestamps.")


def check_rows(rows: list[dict]) -> None:
    if not isinstance(rows, list) or len(rows) > MAX_CUES:
        raise SubtitleError("Invalid cue list.")
    for row in rows:
        check_row(row)


def invalid_text(lines: list[str]) -> bool:
    return not lines or any(not line.strip() or "-->" in line for line in lines)


def audit(
    rows: list[dict], profile: str = "general", duration: int | None = None
) -> dict:
    limits = delivery_profile(profile)
    check_rows(rows)
    if duration is not None and (
        type(duration) is not int or not 0 < duration <= MAX_TIME
    ):
        raise SubtitleError("Media duration must be a positive number of milliseconds.")

    report = []
    previous_end = 0
    strict = profile == "studio"
    for index, row in enumerate(rows):
        start, end = row["start"], row["end"]
        cue_duration = end - start
        issues = []
        if start < 0 or end <= start:
            issues.append(
                {
                    "code": "invalid_timing",
                    "message": "The cue needs a nonnegative start and a later end.",
                    "blocking": True,
                }
            )
        elif start < previous_end:
            issues.append(
                {
                    "code": "overlap",
                    "message": "The cue overlaps an earlier cue or is out of order.",
                    "blocking": True,
                }
            )
        if duration is not None and end > duration:
            issues.append(
                {
                    "code": "outside_media",
                    "message": "The cue ends after the recording.",
                    "blocking": True,
                }
            )
        if 0 < cue_duration < limits.min_duration:
            issues.append(
                {
                    "code": "short_duration",
                    "message": f"The cue lasts less than {limits.min_duration / 1000:g} seconds.",
                    "blocking": strict,
                }
            )
        if cue_duration > limits.max_duration:
            issues.append(
                {
                    "code": "long_duration",
                    "message": f"The cue lasts more than {limits.max_duration / 1000:g} seconds.",
                    "blocking": strict,
                }
            )

        tracks = {}
        for lang, language in TRACKS.items():
            lines = row[lang].strip().splitlines()
            widths = [display_width(line) for line in lines]
            width = max(widths, default=0)
            columns = sum(widths)
            speed = columns * 1000 / cue_duration if cue_duration > 0 else None
            tracks[lang] = {
                "lines": len(lines),
                "width": width,
                "speed": round(speed, 1) if speed is not None else None,
            }
            if invalid_text(lines):
                issues.append(
                    {
                        "code": "invalid_text",
                        "lang": lang,
                        "message": f"{language} text is empty or contains an invalid line.",
                        "blocking": True,
                    }
                )
            if len(lines) > MAX_LINES:
                issues.append(
                    {
                        "code": "line_count",
                        "lang": lang,
                        "message": f"{language} has more than {MAX_LINES} lines.",
                        "blocking": True,
                    }
                )
            if width > limits.columns[lang]:
                issues.append(
                    {
                        "code": "line_width",
                        "lang": lang,
                        "message": f"{language} has a line longer than {limits.columns[lang]} display columns.",
                        "blocking": True,
                    }
                )
            if speed is not None and speed > limits.reading_speed[lang]:
                issues.append(
                    {
                        "code": "reading_speed",
                        "lang": lang,
                        "message": f"{language} reading speed exceeds {limits.reading_speed[lang]} display columns per second.",
                        "blocking": strict,
                    }
                )

        report.append(
            {
                "index": index,
                "start": start,
                "end": end,
                "duration": cue_duration,
                "tracks": tracks,
                "issues": issues,
            }
        )
        if start >= 0 and end > start:
            previous_end = max(previous_end, end)

    return {
        "profile": profile,
        "limits": {"lines": MAX_LINES, **asdict(limits)},
        "cues": report,
    }


def require_delivery(
    rows: list[dict], profile: str, duration: int | None = None
) -> None:
    report = audit(rows, profile, duration)
    blocked = [
        (
            cue["index"] + 1,
            next(issue["message"] for issue in cue["issues"] if issue["blocking"]),
        )
        for cue in report["cues"]
        if any(issue["blocking"] for issue in cue["issues"])
    ]
    if blocked:
        first, message = blocked[0]
        raise SubtitleError(
            f"Export blocked by {len(blocked)} cue(s). Cue {first}: {message}"
        )


def reflow(row: dict, profile: str = "general") -> dict:
    limits = delivery_profile(profile)
    check_row(row)
    if row["start"] < 0 or row["end"] <= row["start"]:
        raise SubtitleError("The cue needs a nonnegative start and a later end.")

    result = dict(row)
    for lang, language in TRACKS.items():
        lines = row[lang].strip().splitlines()
        if invalid_text(lines):
            raise SubtitleError(
                f"{language} text is empty or contains an invalid line."
            )
        if (
            len(lines) <= MAX_LINES
            and max(map(display_width, lines)) <= limits.columns[lang]
        ):
            continue
        text = flatten_caption(row[lang], lang)
        formatted = wrap(text, lang, max_width=limits.columns[lang])
        if formatted is None:
            raise SubtitleError(
                f"{language} does not fit on two lines. Split the cue or revise its text."
            )
        result[lang] = formatted
    return result


def plan_reflow(
    rows: list[dict], profile: str = "general", duration: int | None = None
) -> dict:
    """Find layout fixes that keep the existing text and time range."""
    report = audit(rows, profile, duration)
    changes = []
    skipped = []
    for entry in report["cues"]:
        issues = entry["issues"]
        if not any(issue["code"] in {"line_count", "line_width"} for issue in issues):
            continue
        index = entry["index"]
        if any(
            issue["code"]
            in {"invalid_text", "invalid_timing", "overlap", "outside_media"}
            for issue in issues
        ):
            skipped.append(index)
            continue
        try:
            fixed = reflow(rows[index], profile)
        except SubtitleError:
            skipped.append(index)
        else:
            changes.append({"index": index, "cue": fixed})
    return {"changes": changes, "skipped": skipped}
