import io
import unittest
import zipfile

from subtitle_cli.core import Cue, SubtitleError
from subtitle_cli.formats import parse_cues
from subtitle_cli.studio_quality import audit, plan_reflow, reflow
from subtitle_cli.studio_server import export_pair, pair


class StudioTests(unittest.TestCase):
    def test_export_has_two_tracks_with_edited_shared_times(self):
        rows = pair(
            [Cue(300, 1700, "First"), Cue(1900, 3000, "Second")],
            [Cue(300, 1700, "我就说："), Cue(1900, 3000, "第二句")],
        )
        rows[0]["end"] = 1800
        rows[1]["en"] = "Edited"
        name, data = export_pair({"format": "srt", "cues": rows, "title": "Test clip"})
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(
                set(archive.namelist()), {f"{name}.en.srt", f"{name}.zh.srt"}
            )
            english, chinese = [
                parse_cues(archive.read(f"{name}.{lang}.srt").decode(), ".srt")
                for lang in ("en", "zh")
            ]
        self.assertEqual(english, [Cue(300, 1800, "First"), Cue(1900, 3000, "Edited")])
        self.assertEqual(
            chinese, [Cue(300, 1800, "我就说:"), Cue(1900, 3000, "第二句")]
        )

    def test_import_and_export_reject_conflicting_timelines(self):
        with self.assertRaisesRegex(SubtitleError, "identical"):
            pair([Cue(0, 1000, "First")], [Cue(0, 1001, "第一句")])
        rows = [
            {"start": 0, "end": 1100, "en": "First", "zh": "第一句"},
            {"start": 1000, "end": 2000, "en": "Second", "zh": "第二句"},
        ]
        with self.assertRaisesRegex(SubtitleError, "overlapping"):
            export_pair({"format": "vtt", "cues": rows, "title": "Test clip"})

    def test_merged_cue_cannot_pass_profiled_export(self):
        rows = [{"start": 0, "end": 8000, "en": "First\nSecond\nThird", "zh": "第一句"}]
        payload = {"format": "srt", "cues": rows, "title": "Test clip"}
        self.assertTrue(export_pair(payload)[1])
        with self.assertRaisesRegex(SubtitleError, "Cue 1"):
            export_pair({**payload, "profile": "general"})

    def test_general_reports_speed_and_studio_blocks_it(self):
        rows = [
            {
                "start": 0,
                "end": 1000,
                "en": "A wordy cue with little time.",
                "zh": "一句话",
            }
        ]
        payload = {"format": "srt", "cues": rows, "title": "Test clip"}
        general = audit(rows, "general")["cues"][0]
        self.assertEqual(general["index"], 0)
        self.assertEqual(general["tracks"]["en"]["speed"], len(rows[0]["en"]))
        self.assertEqual(
            [(issue["code"], issue["blocking"]) for issue in general["issues"]],
            [("reading_speed", False)],
        )
        self.assertTrue(export_pair({**payload, "profile": "general"})[1])
        with self.assertRaisesRegex(SubtitleError, "reading speed"):
            export_pair({**payload, "profile": "studio"})

    def test_audit_flags_timing_and_counts_full_width_characters(self):
        rows = [
            {"start": 0, "end": 1500, "en": "First", "zh": "你好"},
            {"start": 1000, "end": 2500, "en": "Second", "zh": "再见"},
        ]
        report = audit(rows, "general", duration=2000)["cues"]
        self.assertEqual(report[0]["tracks"]["zh"]["width"], 4)
        self.assertEqual(
            [issue["code"] for issue in report[1]["issues"]],
            ["overlap", "outside_media"],
        )

    def test_reflow_preserves_words_and_timing(self):
        cue = {
            "start": 123,
            "end": 3820,
            "en": "A silent\nmorning in the city,\nafter a long night.",
            "zh": "日出后，我坐在\n窗前看着街道，\n等候第一班公车。",
        }
        revised = reflow(cue, "studio")
        self.assertEqual((revised["start"], revised["end"]), (123, 3820))
        self.assertEqual(revised["en"].split(), cue["en"].split())
        self.assertEqual(revised["zh"].replace("\n", ""), cue["zh"].replace("\n", ""))
        self.assertTrue(
            all(
                track["lines"] <= 2
                for track in audit([revised], "studio")["cues"][0]["tracks"].values()
            )
        )

    def test_reflow_rejects_cue_that_needs_splitting(self):
        cue = {"start": 0, "end": 5000, "en": "Words " * 30, "zh": "一句话"}
        with self.assertRaisesRegex(SubtitleError, "Split"):
            reflow(cue)

    def test_reflow_plan_keeps_timing_and_skips_oversize_text(self):
        rows = [
            {"start": 100, "end": 3000, "en": "One\nshort\nphrase.", "zh": "一句话"},
            {"start": 3100, "end": 6200, "en": "Too many words " * 12, "zh": "一句话"},
        ]
        plan = plan_reflow(rows)
        self.assertEqual(plan["skipped"], [1])
        self.assertEqual([change["index"] for change in plan["changes"]], [0])
        fixed = plan["changes"][0]["cue"]
        self.assertEqual((fixed["start"], fixed["end"]), (100, 3000))
        self.assertEqual(fixed["en"].split(), rows[0]["en"].split())
        self.assertEqual(rows[0]["en"].splitlines(), ["One", "short", "phrase."])
