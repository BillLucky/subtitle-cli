"""Suggest bilingual cue boundaries for review in Studio."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from itertools import accumulate

from .core import SubtitleError
from .layout import LINE_WIDTH, boundary, display_width, flatten_caption, wrap

CANDIDATE_LIMIT = 40
LEADING_PUNCTUATION = "，。！？、；：…)]}）】》」』”’»,.!?;:%"
TRAILING_OPENING = "([{（【《「『“‘«"


@dataclass(frozen=True)
class _Cut:
    offset: int
    fraction: float
    strength: int
    ordinal: int
    cost: float


def _offsets(text: str, lang: str) -> set[int]:
    offsets = {index for index, char in enumerate(text) if char == " "}
    if lang == "zh":
        import jieba

        offsets.update(end for _, _, end in jieba.tokenize(text) if end < len(text))
    return offsets


def _candidates(
    text: str, lang: str, columns: int, target: float
) -> tuple[list[_Cut], dict[int, int]]:
    widths = list(accumulate(map(display_width, text), initial=0))
    total = widths[-1]
    punctuation = {7: 0, 12: 0}
    cuts = []
    for offset in sorted(_offsets(text, lang)):
        if not offset or text[offset - 1] == " ":
            continue
        right = offset + (text[offset] == " ")
        left_char, right_char = text[offset - 1], text[right]
        if (
            left_char in TRAILING_OPENING
            or right_char in LEADING_PUNCTUATION
            or unicodedata.category(right_char).startswith("M")
            or "\u200d" in (left_char, right_char)
        ):
            continue
        if right == offset and all(
            unicodedata.east_asian_width(char) not in "WF"
            for char in (left_char, right_char)
        ):
            continue

        strength = boundary(
            text[max(0, offset - 80) : offset], text[right : right + 30], lang
        )
        left_width, right_width = widths[offset], total - widths[right]
        if not min(left_width, right_width):
            continue
        if strength in punctuation:
            punctuation[strength] += 1
        fraction = left_width / (left_width + right_width)
        overflow = max(0, max(left_width, right_width) - 2 * columns)
        cost = (
            45 * abs(fraction - target)
            + 0.25 * overflow
            + 2 * max(0, 7 - min(left_width, right_width))
            - strength
        )
        cuts.append(
            _Cut(offset, fraction, strength, punctuation.get(strength, 0), cost)
        )

    cuts.sort(key=lambda cut: (cut.cost, cut.offset))
    return cuts[:CANDIDATE_LIMIT], punctuation


def _pair_cost(en: _Cut, zh: _Cut, matched_punctuation: set[int]) -> float:
    ratio_distance = abs(en.fraction - zh.fraction)
    cost = en.cost + zh.cost + 60 * ratio_distance
    if en.strength >= 6 and zh.strength >= 6:
        # Condensed translations often reach the same clause at a different character count.
        cost -= 12 + 25 * ratio_distance
    if en.strength == zh.strength and en.strength in matched_punctuation:
        # Matching punctuation order is useful even when a translation is much shorter.
        cost += -23 if en.ordinal == zh.ordinal else 31
    return cost


def suggest_split(
    row: dict,
    preferred_ms: int | None = None,
    *,
    columns: dict[str, int] | None = None,
) -> dict:
    """Suggest one shared cut, with text-based timing if the playhead is unavailable."""
    start, end = row["start"], row["end"]
    if type(start) is not int or type(end) is not int or start < 0 or end - start < 2:
        raise SubtitleError("A split needs a valid cue at least two milliseconds long.")
    if preferred_ms is not None and type(preferred_ms) is not int:
        raise SubtitleError("Expected a split time in whole milliseconds.")
    duration = end - start
    target = 0.5
    use_preferred = False
    if preferred_ms is not None and start < preferred_ms < end:
        preferred = (preferred_ms - start) / duration
        if 0.08 <= preferred <= 0.92:
            target = preferred
            use_preferred = True
    columns = columns or {"en": LINE_WIDTH, "zh": LINE_WIDTH}

    texts = {lang: flatten_caption(row[lang], lang) for lang in ("en", "zh")}
    english, en_punctuation = _candidates(texts["en"], "en", columns["en"], target)
    chinese, zh_punctuation = _candidates(texts["zh"], "zh", columns["zh"], target)
    if not english or not chinese:
        raise SubtitleError("Both tracks need a word or punctuation boundary to split.")

    matched_punctuation = {
        kind for kind, count in en_punctuation.items() if count == zh_punctuation[kind]
    }
    en, zh = min(
        ((en, zh) for en in english for zh in chinese),
        key=lambda cuts: _pair_cost(*cuts, matched_punctuation),
    )
    estimate = start + round(duration * (en.fraction + zh.fraction) / 2)
    split = preferred_ms if use_preferred else max(start + 1, min(end - 1, estimate))
    before = {"start": start, "end": split}
    after = {"start": split, "end": end}
    for lang, cut in (("en", en), ("zh", zh)):
        text = texts[lang]
        halves = (text[: cut.offset].strip(), text[cut.offset :].strip())
        for cue, half in zip((before, after), halves):
            cue[lang] = wrap(half, lang, max_width=columns[lang]) or half
    return {"before": before, "after": after}
