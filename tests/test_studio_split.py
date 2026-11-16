import unittest

from subtitle_cli.core import SubtitleError
from subtitle_cli.layout import display_width
from subtitle_cli.studio_split import suggest_split


class StudioSplitTests(unittest.TestCase):
    def test_pairs_sentence_boundaries_with_one_shared_time(self):
        row = {
            "start": 1000,
            "end": 7200,
            "en": "We took the old road. The village was quiet by dusk.",
            "zh": "我们走了旧路。傍晚时，村子安静了下来。",
        }

        split = suggest_split(row, preferred_ms=3900)
        before, after = split["before"], split["after"]
        self.assertEqual((before["start"], before["end"]), (1000, 3900))
        self.assertEqual((after["start"], after["end"]), (3900, 7200))
        self.assertEqual(before["en"], "We took the old road.")
        self.assertEqual(before["zh"], "我们走了旧路。")
        self.assertEqual(after["en"], "The village was quiet by dusk.")
        self.assertEqual(after["zh"], "傍晚时，村子安静了下来。")

    def test_long_merge_can_be_split_repeatedly_without_losing_text(self):
        row = {
            "start": 0,
            "end": 18_000,
            "en": ("The buses leave early, even when it rains. " * 9).strip(),
            "zh": "公交车很早就发车，\n即使下雨\n也一样。" * 9,
        }
        split = suggest_split(row)
        before, after = split["before"], split["after"]
        split_again = suggest_split(after)
        chunks = [before, split_again["before"], split_again["after"]]

        self.assertEqual(chunks[0]["start"], row["start"])
        self.assertEqual(chunks[-1]["end"], row["end"])
        for left, right in zip(chunks, chunks[1:]):
            self.assertEqual(left["end"], right["start"])
        self.assertEqual(
            " ".join(" ".join(cue["en"].split()) for cue in chunks), row["en"]
        )
        self.assertEqual(
            "".join("".join(cue["zh"].split()) for cue in chunks),
            row["zh"].replace("\n", ""),
        )

    def test_condensed_translation_keeps_paired_clauses_together(self):
        row = {
            "start": 1000,
            "end": 8900,
            "en": "My friends had a bicycle, my neighbors had a bicycle, and my parents didn't have money for it.",
            "zh": "我的朋友们有自行车，我的邻居也有，但我父母没钱买。",
        }
        split = suggest_split(row)
        self.assertEqual(
            split["after"]["en"], "and my parents didn't have money for it."
        )
        self.assertEqual(split["after"]["zh"], "但我父母没钱买。")

    def test_formatting_respects_profile_when_each_half_fits(self):
        row = {
            "start": 1000,
            "end": 9000,
            "en": "Everyone gets a fair chance. We can now make a fresh start.",
            "zh": "每一个人都有公平参与这次活动的机会。我们现在总算可以重新开始。",
        }
        split = suggest_split(row, columns={"en": 42, "zh": 32})
        for cue in split.values():
            self.assertLessEqual(len(cue["zh"].splitlines()), 2)
            self.assertLessEqual(max(map(display_width, cue["zh"].splitlines())), 32)
        self.assertEqual(
            "".join(split["before"]["zh"].split()),
            "每一个人都有公平参与这次活动的机会。",
        )

    def test_a_single_english_word_has_no_safe_split(self):
        with self.assertRaisesRegex(SubtitleError, "Both tracks need"):
            suggest_split(
                {"start": 0, "end": 2000, "en": "Undivided", "zh": "不可分割"}
            )
