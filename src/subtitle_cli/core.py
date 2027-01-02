import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

LANGUAGES = {
    "zh": "Chinese",
    "en": "English",
    "ja": "Japanese",
    "ko": "Korean",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "ru": "Russian",
}
CJK = {"zh", "ja"}
LANGUAGE_CODES = {name.lower(): code for code, name in LANGUAGES.items()}
MEDIA = {".mp4", ".mkv", ".mov", ".webm", ".mp3", ".m4a", ".wav", ".flac"}
SUBTITLES = {".srt", ".vtt"}


class SubtitleError(Exception):
    pass


@dataclass(frozen=True)
class Cue:
    start: int
    end: int
    text: str


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        delete=False,
    ) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text)
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def write_json(path: Path, value) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
