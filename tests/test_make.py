import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from subtitle_cli.core import Cue
from subtitle_cli.formats import render
from subtitle_cli.make import discover, process


class MakeTests(unittest.TestCase):
    def test_folder_prefers_a_matching_source_subtitle(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "lesson.mp4").touch()
            (folder / "lesson.en.srt").touch()
            (folder / "lesson.zh.srt").touch()
            (folder / "other.mp4").touch()
            self.assertEqual(
                [path.name for path in discover(folder)],
                ["lesson.en.srt", "other.mp4"],
            )
            self.assertEqual(
                discover(folder / "lesson.mp4"),
                [folder / "lesson.en.srt"],
            )

    def test_file_auto_detects_subtitle_language_and_skips_completed_pair(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder / "lesson.en.srt"
            source.write_text(render([Cue(500, 1800, "Hello.")], "srt"))
            output = folder / "delivery"
            args = SimpleNamespace(
                input=source,
                output=output,
                source="auto",
                format=["srt"],
                also=[],
                config=None,
                context="",
                offline=True,
                force=False,
                asr_model="unused",
                aligner="unused",
                audio_track=0,
            )

            def export(job):
                self.assertEqual(job.command, "translate")
                self.assertEqual(job.source, "en")
                job.output.mkdir()
                for language in ("en", "zh"):
                    (job.output / f"lesson.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            with patch("subtitle_cli.cli.export_tracks", side_effect=export) as run:
                process(args)
                process(args)
                run.assert_called_once()
            stamp = json.loads((output / "lesson.source.json").read_text())
            self.assertEqual(stamp[0], str(source.resolve()))
            self.assertEqual(stamp[3], "en")


if __name__ == "__main__":
    unittest.main()
