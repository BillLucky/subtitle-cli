import html
import re
from pathlib import Path
from xml.sax.saxutils import escape

from .core import Cue, SubtitleError
from .layout import LINE_WIDTH, MAX_DURATION, display_width

TIMESTAMP = re.compile(r"(?:(\d{2,}):)?(\d{2}):(\d{2})[,.](\d{3})")
TIMING = re.compile(r"(\S+)[ \t]+-->[ \t]+(\S+)(?:[ \t]+.*)?")
FORMATS = ("srt", "vtt", "txt")


def parse_time(value: str) -> int:
    match = TIMESTAMP.fullmatch(value)
    if not match:
        raise SubtitleError(f"Invalid timestamp: {value}")
    hours, minutes, seconds, ms = (int(part or 0) for part in match.groups())
    if minutes >= 60 or seconds >= 60:
        raise SubtitleError(f"Invalid timestamp: {value}")
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms


def timestamp(ms: int, fmt: str = "srt") -> str:
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    separator = "," if fmt == "srt" else "."
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{millis:03}"


def read_cues(path: Path) -> list[Cue]:
    return parse_cues(path.read_text(encoding="utf-8-sig"), path.suffix)


def parse_cues(text: str, suffix: str) -> list[Cue]:
    suffix = suffix.lower()
    if suffix not in (".srt", ".vtt"):
        raise SubtitleError("Expected a UTF-8 SRT or WebVTT input")
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    result = []
    for block in re.split(r"\n[ \t]*\n+", text):
        rows = block.splitlines()
        if not rows:
            continue
        if suffix == ".vtt" and rows[0].split()[0] in {
            "WEBVTT",
            "NOTE",
            "STYLE",
            "REGION",
        }:
            continue
        timing_row = 0 if "-->" in rows[0] else 1
        match = (
            TIMING.fullmatch(rows[timing_row].strip())
            if len(rows) > timing_row
            else None
        )
        if not match:
            raise SubtitleError(f"Invalid cue block near cue {len(result) + 1}")
        start, end = map(parse_time, match.groups())
        body = "\n".join(rows[timing_row + 1 :]).strip()
        if suffix == ".vtt":
            body = html.unescape(re.sub(r"<[^>]*>", "", body))
        result.append(Cue(start, end, body))
    validate(result)
    return result


def validate(cues: list[Cue], duration: int | None = None) -> None:
    if not cues:
        raise SubtitleError("No subtitle cues")
    previous = 0
    for index, cue in enumerate(cues, 1):
        if not (previous <= cue.start < cue.end):
            raise SubtitleError(f"Cue {index} has an invalid or overlapping time range")
        if duration is not None and cue.end > duration:
            raise SubtitleError(f"Cue {index} ends after the audio")
        if not cue.text.strip() or any(
            not line.strip() for line in cue.text.splitlines()
        ):
            raise SubtitleError(f"Cue {index} has an empty subtitle line")
        previous = cue.end


def render(cues: list[Cue], fmt: str) -> str:
    if fmt not in FORMATS:
        raise SubtitleError(f"Unsupported output format: {fmt}")
    validate(cues)
    if fmt == "txt":
        return "\n".join(" ".join(cue.text.split()) for cue in cues) + "\n"
    blocks = []
    for index, cue in enumerate(cues, 1):
        interval = f"{timestamp(cue.start, fmt)} --> {timestamp(cue.end, fmt)}"
        if fmt == "srt":
            blocks.append(f"{index}\n{interval}\n{cue.text}")
        else:
            blocks.append(f"{interval}\n{escape(cue.text)}")
    return ("WEBVTT\n\n" if fmt == "vtt" else "") + "\n\n".join(blocks) + "\n"


def protect_dialogue_prefix(text: str, target: str) -> str:
    # 100LS interprets a short Han phrase followed by a fullwidth colon as a speaker label.
    if target == "zh":
        for line in text.splitlines():
            prefix, delimiter, _ = line.partition("：")
            if (
                delimiter
                and 1 <= len(prefix) <= 6
                and all("\u4e00" <= char <= "\u9fa5" for char in prefix)
            ):
                text = text.replace(line, line.replace("：", ":", 1), 1)
    return text


def quality(cues: list[Cue]) -> dict:
    layout, fast, brief = [], [], []
    for index, cue in enumerate(cues, 1):
        lines = cue.text.splitlines()
        duration = cue.end - cue.start
        if (
            len(lines) > 2
            or max(map(display_width, lines)) > LINE_WIDTH
            or duration > MAX_DURATION
        ):
            layout.append(index)
        if display_width("".join(lines)) * 1000 > 24 * duration:
            fast.append(index)
        if duration < 830:
            brief.append(index)
    return {"layout": layout, "fast": fast, "brief": brief}
