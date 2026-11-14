import io
import unittest
import zipfile

from subtitle_cli.core import Cue, SubtitleError
from subtitle_cli.formats import parse_cues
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
