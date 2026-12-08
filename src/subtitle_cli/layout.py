from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from .core import CJK, Cue, SubtitleError

LINE_WIDTH = 42
MAX_DURATION = 6500
SENTENCE = re.compile(r"[。！？!?….]$")
CLOSING = "\"'’”»」』】）》）)]}"
OPENING = "\"'‘“«「『【《（([{"
ABBREVIATION = re.compile(
    r"(?:\b(?:mr|mrs|ms|dr|st|jr|sr|prof|vs)\.|(?:\b[A-Za-z]\.)+)$", re.I
)
CONNECTOR = {
    "en": {
        "and",
        "but",
        "because",
        "although",
        "if",
        "when",
        "while",
        "where",
        "which",
        "so",
        "then",
    },
    "es": {"pero", "porque", "aunque", "cuando", "que", "si"},
    "fr": {"mais", "puisque", "lorsque", "alors", "quand", "si"},
    "de": {"aber", "weil", "wenn", "obwohl", "dass", "sondern"},
    "it": {"ma", "perché", "mentre", "quando", "se"},
    "pt": {"mas", "porque", "quando", "embora", "se"},
    "ru": {"но", "потому", "когда", "если", "хотя", "однако"},
    "zh": {
        "但是",
        "所以",
        "因为",
        "如果",
        "然后",
        "而且",
        "不过",
        "虽然",
        "或者",
        "只是",
        "就是",
        "除了",
    },
    "ja": {"しかし", "そして", "だから", "それで", "ただ", "ところが"},
    "ko": {"하지만", "그런데", "그래서", "그리고", "그러나"},
}
WEAK_END = {
    "a",
    "an",
    "the",
    "to",
    "of",
    "in",
    "at",
    "my",
    "your",
    "its",
    "is",
    "are",
    "can",
}


@dataclass(frozen=True)
class Word:
    start: int
    end: int
    left: int
    right: int


def display_width(text: str) -> int:
    return sum(
        2 if unicodedata.east_asian_width(char) in "WF" else 1
        for char in text
        if unicodedata.category(char)[0] != "M"
    )


def flatten_caption(text: str, lang: str) -> str:
    """Join caption lines, keeping spaces between Latin words."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lang != "zh" or not lines:
        return " ".join(text.split())

    parts = [lines[0]]
    for left, right in zip(lines, lines[1:]):
        if display_width(left[-1]) != 2 or display_width(right[0]) != 2:
            parts.append(" ")
        parts.append(right)
    return " ".join("".join(parts).split())


def boundary(left: str, right: str, lang: str) -> int:
    tail = left.rstrip(CLOSING)
    if tail and SENTENCE.search(tail[-1:]) and not ABBREVIATION.search(tail):
        return 12
    if tail.endswith((",", "，", "、", ":", "：", ";", "；", "—")):
        return 7
    head = right.lstrip(OPENING).lower()
    connectors = CONNECTOR.get(lang, ())
    if lang in CJK:
        if any(head.startswith(term) for term in connectors):
            return 6
    elif head.split(maxsplit=1) and head.split(maxsplit=1)[0] in connectors:
        return 6
    if lang == "en":
        end_word = tail.lower().rsplit(" ", 1)[-1]
        start_word = head.split(maxsplit=1)[0] if head else ""
        if end_word in WEAK_END or start_word in {
            "of",
            "about",
            "is",
            "are",
            "has",
            "have",
        }:
            return -6
        if re.search(r"\b[A-Z][a-z]+$", tail) and re.match(r"[A-Z][a-z]+", right):
            return -6
    if (left and right) and (
        right[0] in CLOSING + "，。！？、；：,.!?;:%" or left[-1] in OPENING
    ):
        return -8
    return 0


def wrap(
    text: str, lang: str, *, lexical: bool = True, max_width: int = LINE_WIDTH
) -> str | None:
    text = " ".join(text.split())
    width = display_width(text)
    if width <= max_width:
        return text
    if width > max_width * 2 + 1:
        return None
    if lexical and lang == "zh":
        import jieba

        lexical_cuts = {end for _, _, end in jieba.tokenize(text)}
    else:
        lexical_cuts = None
    choices = []
    for index, char in enumerate(text[1:], 1):
        if char != " ":
            if lang not in CJK or not (
                unicodedata.east_asian_width(char) in "WF"
                or unicodedata.east_asian_width(text[index - 1]) in "WF"
            ):
                continue
        left, right = text[:index].rstrip(), text[index:].lstrip()
        if right[:1] in "，。！？、；：,.!?;:%" or left[-1:] in "“‘「『《（([":
            continue
        first, second = display_width(left), display_width(right)
        if max(first, second) <= max_width:
            score = abs(first - second) - 3 * boundary(left, right, lang)
            if first > second:
                score += 3
            if lexical_cuts is not None and index not in lexical_cuts and char != " ":
                score += 20
            choices.append((score, left, right))
    if not choices:
        return None
    _, left, right = min(choices)
    return f"{left}\n{right}"


def kept(char: str) -> bool:
    return char == "'" or unicodedata.category(char)[0] in "LN"


def map_words(part: dict, duration: int) -> tuple[str, list[Word]]:
    text = part["text"].strip()
    rows = part["words"]
    if not rows:
        return "", []
    start_ms = round(part["start"] * 1000)
    end_ms = min(duration, round(part["end"] * 1000))
    positions = [index for index, char in enumerate(text) if kept(char)]
    compact = "".join(text[i] for i in positions)
    if "".join(row["text"] for row in rows) != compact:
        raise SubtitleError(
            f"ASR word alignment did not preserve the transcript near {start_ms / 1000:.1f}s"
        )
    cuts = [0]
    consumed = 0
    for row in rows[:-1]:
        consumed += len(row["text"])
        left_end = positions[consumed - 1] + 1
        right_start = positions[consumed]
        cursor = right_start
        opening = OPENING
        if left_end < right_start and not any(
            c.isspace() for c in text[left_end:right_start]
        ):
            opening = opening.replace('"', "").replace("'", "")
        while cursor > left_end and text[cursor - 1] in opening:
            cursor -= 1
        cuts.append(cursor)
    cuts.append(len(text))
    # Keep the transcript order even when the aligner estimates overlapping word intervals.
    words = [
        Word(
            max(start_ms, min(end_ms - 1, start_ms + round(row["start"] * 1000))),
            max(start_ms + 1, min(end_ms, start_ms + round(row["end"] * 1000))),
            left,
            right,
        )
        for row, left, right in zip(rows, cuts, cuts[1:])
    ]
    return text, words


@lru_cache(maxsize=1)
def chinese_converter():
    from opencc import OpenCC

    return OpenCC("t2s")


def cut_cues(
    text: str, words: list[Word], lang: str, replacements: list[tuple[str, str]]
) -> list[Cue]:
    if not words:
        return []
    if lang == "zh":
        import jieba

        # Qwen aligns Han characters individually. Prefer breaks between lexical units.
        word_ends = {end for _, _, end in jieba.tokenize(text, HMM=True)}
    else:
        word_ends = None

    corrections = [
        (
            re.compile(
                rf"(?<!\w){re.escape(old)}(?!\w)" if old.isascii() else re.escape(old)
            ),
            new,
        )
        for old, new in replacements
    ]
    protected = set()
    for pattern, _ in corrections:
        for match in pattern.finditer(text):
            protected.update(
                word.right for word in words if match.start() < word.right < match.end()
            )

    break_scores = [0]
    for left, right in zip(words, words[1:]):
        head = text[right.left : right.left + 24].strip()
        tail = text[max(0, left.right - 24) : left.right].strip()
        strength = boundary(tail, head, lang)
        if tail.endswith(("’", "-", "‑")) and not text[left.right - 1].isspace():
            strength = -16
        break_scores.append(strength)
    break_scores.append(12)

    best = [float("inf")] * len(words) + [0.0]
    next_cue = {}
    for i in range(len(words) - 1, -1, -1):
        start = words[i].start
        internal_penalty = 0
        for j in range(i + 1, min(len(words), i + 90) + 1):
            last = words[j - 1]
            if j > i + 1:
                prior = words[j - 2]
                if last.start - prior.end > 800:
                    break
                if break_scores[j - 1] >= 12:
                    internal_penalty += 10
            raw = text[words[i].left : last.right].strip()
            if last.right in protected:
                continue
            for pattern, replacement in corrections:
                raw = pattern.sub(lambda _: replacement, raw)
            if display_width(raw) > LINE_WIDTH * 2 + 1:
                break
            # An aligner can stretch an isolated word across trailing silence.
            # Give that word a bounded cue without moving the next word.
            last_end = min(last.end, start + MAX_DURATION) if j == i + 1 else last.end
            if last_end - start > MAX_DURATION:
                break
            raw = chinese_converter().convert(raw) if lang == "zh" else raw
            if not wrap(raw, lang, lexical=False):
                continue
            following = words[j] if j < len(words) else None
            gap = (following.start - last_end) if following else 0
            end = max(start + 1, last_end)
            if following:
                if following.start <= start:
                    continue
                end = min(end, following.start)
            duration = end - start
            if duration > MAX_DURATION:
                continue

            strength = break_scores[j]
            if word_ends is not None and last.right not in word_ends and gap < 300:
                strength -= 14
            if gap >= 280:
                strength += min(gap / 65, 8)
            score = 14 - strength + internal_penalty + best[j]
            score += max(0, (850 - duration) / 65)
            if strength < 7 and following is not None and i > 0:
                score += max(0, (1700 - duration) / 140)
            score += max(0, display_width(raw) / max(duration / 1000, 0.2) - 21) * 0.7
            score += max(0, (duration - 4500) / 550)
            if score < best[i]:
                best[i] = score
                next_cue[i] = (j, Cue(start, end, raw))
    if 0 not in next_cue:
        raise SubtitleError(f"Cannot lay out speech near {words[0].start / 1000:.1f}s")
    cues = []
    i = 0
    while i < len(words):
        i, cue = next_cue[i]
        cues.append(Cue(cue.start, cue.end, wrap(cue.text, lang) or cue.text))
    return cues


def segment(
    transcript: dict, replacements: list[tuple[str, str]] | None = None
) -> list[Cue]:
    cues = []
    for part in transcript["parts"]:
        text, words = map_words(part, transcript["duration_ms"])
        cues.extend(cut_cues(text, words, transcript["language"], replacements or []))
    # Fill short reading windows using only available space after the spoken cue.
    expanded = []
    for index, cue in enumerate(cues):
        next_start = (
            cues[index + 1].start
            if index + 1 < len(cues)
            else transcript["duration_ms"]
        )
        width = display_width(cue.text.replace("\n", ""))
        reading_time = min(MAX_DURATION, max(850, round(width * 1000 / 24)))
        desired = max(cue.end, min(cue.start + reading_time, cue.end + 450))
        expanded.append(Cue(cue.start, min(desired, next_start), cue.text))
    return expanded
