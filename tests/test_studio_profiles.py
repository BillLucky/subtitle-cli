import unittest

from subtitle_cli.core import SubtitleError
from subtitle_cli.studio_quality import (
    audit,
    normalize_delivery_profile,
    plan_reflow,
    require_delivery,
)
from subtitle_cli.studio_server import export_pair

PROFILE = {
    "name": " Client training ",
    "columns": {"en": 20, "zh": 16},
    "reading_speed": {"en": 18, "zh": 14},
    "min_duration": 1000,
    "max_duration": 5000,
    "min_gap": 80,
}


class CustomProfileTests(unittest.TestCase):
    def test_profile_is_normalized_before_sharing(self):
        profile = normalize_delivery_profile(
            {
                **PROFILE,
                "columns": {**PROFILE["columns"], "fr": 24},
                "unrecognized": "discarded",
            }
        )
        self.assertEqual(profile, {**PROFILE, "name": "Client training"})
        result = audit([], profile)
        self.assertEqual(result["profile"], "Client training")
        self.assertEqual(result["limits"]["min_gap"], 80)

    def test_malformed_limits_are_rejected(self):
        for changes in (
            {"columns": {"en": 20}},
            {"reading_speed": {"en": True, "zh": 20}},
            {"max_duration": 900},
            {"min_gap": -1},
            {"name": "   "},
        ):
            with self.subTest(changes=changes), self.assertRaises(SubtitleError):
                normalize_delivery_profile({**PROFILE, **changes})

    def test_gap_blocks_export_until_it_meets_client_limit(self):
        rows = [
            {"start": 100, "end": 1600, "en": "Please sit.", "zh": "请坐。"},
            {"start": 1640, "end": 3200, "en": "Thank you.", "zh": "谢谢。"},
        ]
        result = audit(rows, PROFILE)
        self.assertFalse(result["cues"][0]["issues"])
        (issue,) = result["cues"][1]["issues"]
        self.assertEqual(issue["code"], "short_gap")
        self.assertEqual((issue["actual"], issue["minimum"]), (40, 80))
        self.assertTrue(issue["blocking"])

        payload = {"format": "srt", "cues": rows, "title": "Test clip"}
        self.assertTrue(export_pair({**payload, "profile": "general"})[1])
        with self.assertRaisesRegex(SubtitleError, r"Cue 2: .*80 ms"):
            export_pair({**payload, "profile": PROFILE})
        rows[1]["start"] = 1680
        self.assertTrue(export_pair({**payload, "profile": PROFILE})[1])

    def test_custom_profile_keeps_timing_and_speed_strict(self):
        rows = [
            {
                "start": 0,
                "end": 900,
                "en": "Welcome to training.",
                "zh": "欢迎参加培训。",
            },
            {"start": 1000, "end": 6001, "en": "Please sit.", "zh": "请坐。"},
        ]
        report = audit(rows, PROFILE)["cues"]
        self.assertEqual(
            [issue["code"] for issue in report[0]["issues"]],
            ["short_duration", "reading_speed", "reading_speed"],
        )
        self.assertEqual(
            [issue["code"] for issue in report[1]["issues"]], ["long_duration"]
        )
        self.assertTrue(
            all(issue["blocking"] for row in report for issue in row["issues"])
        )
        with self.assertRaisesRegex(SubtitleError, "Export blocked by 2 cue"):
            require_delivery(rows, PROFILE)

    def test_reflow_uses_custom_columns_and_preserves_timecode(self):
        row = {
            "start": 100,
            "end": 3000,
            "en": "Before class, check the sound.",
            "zh": "上课之前，请检查声音。",
        }
        self.assertFalse(plan_reflow([row])["changes"])
        plan = plan_reflow([row], PROFILE)
        (change,) = plan["changes"]
        reflowed = change["cue"]
        self.assertEqual((reflowed["start"], reflowed["end"]), (100, 3000))
        self.assertEqual(reflowed["en"].split(), row["en"].split())
        self.assertEqual(reflowed["zh"].replace("\n", ""), row["zh"])
        self.assertEqual(len(reflowed["en"].splitlines()), 2)
        self.assertEqual(len(reflowed["zh"].splitlines()), 2)
