import contextlib
import errno
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subtitle_cli.cli import main
from subtitle_cli.core import Cue, SubtitleError
from subtitle_cli.deliver import (
    default_delivery,
    deliver_project,
    parse_subtitle_name,
)
from subtitle_cli.formats import render


def build_project(base: Path, name: str = "Lesson One"):
    videos = base / "videos"
    videos.mkdir(exist_ok=True)
    video = videos / f"{name}.mp4"
    video.write_bytes(b"video-bytes")
    project = base / f"{name}.subtitles"
    title = project / name
    title.mkdir(parents=True)
    text = render([Cue(500, 1800, "Hello.")], "srt")
    for language in ("en", "zh"):
        (title / f"{name}.{language}.srt").write_text(text, encoding="utf-8")
    (title / f"{name}.source.json").write_text(
        json.dumps([str(video.resolve()), 11, 0, "auto", ["srt"], [], "", "m", "a", 0]),
        encoding="utf-8",
    )
    (title / f"{name}.qa.json").write_text(
        json.dumps({"tracks": {}, "untranslated": []}), encoding="utf-8"
    )
    (title / "status.json").write_text(
        json.dumps({"state": "complete"}), encoding="utf-8"
    )
    (title / ".state").mkdir()
    (title / ".state" / "cache.json").write_text("{}", encoding="utf-8")
    (project / "batch-status.json").write_text(
        json.dumps(
            {
                "jobs": [
                    {"name": name, "output": str(title), "input": str(video)}
                ]
            }
        ),
        encoding="utf-8",
    )
    (project / "batch-report.md").write_text("# report\n", encoding="utf-8")
    return project, title, video


class DeliverTests(unittest.TestCase):
    def test_parses_language_tagged_subtitle_names(self):
        self.assertEqual(
            parse_subtitle_name("Lesson.v2.en.srt"), ("Lesson.v2", "en", "srt")
        )
        self.assertIsNone(parse_subtitle_name("Lesson.srt"))
        self.assertIsNone(parse_subtitle_name("Lesson.xx.srt"))
        self.assertIsNone(parse_subtitle_name("Lesson.en.json"))

    def test_deliver_hardlinks_video_and_copies_subtitles_without_moving_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, title, video = build_project(base)
            output = base / "delivery"
            report = deliver_project(project, output)

            delivered_video = output / "Lesson One.mp4"
            self.assertTrue(delivered_video.is_file())
            self.assertTrue(os.path.samefile(video, delivered_video))
            self.assertTrue(video.exists())
            self.assertTrue((output / "Lesson One.en.srt").is_file())
            self.assertTrue((output / "Lesson One.zh.srt").is_file())
            self.assertEqual(report["titles"][0]["video"], "linked")
            self.assertEqual(report["failures"], [])
            self.assertTrue((title / "Lesson One.en.srt").is_file())
            self.assertTrue((title / "Lesson One.qa.json").is_file())
            self.assertTrue((project / "delivery.json").is_file())

            deliver_project(project, output)
            self.assertTrue(os.path.samefile(video, delivered_video))

    def test_default_delivery_sits_beside_project(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, _, _ = build_project(base)
            self.assertEqual(
                default_delivery(project), base / "Lesson One.delivery"
            )
            report = deliver_project(project)
            expected = base / "Lesson One.delivery"
            self.assertEqual(report["output"], str(expected.resolve()))
            self.assertTrue((expected / "Lesson One.zh.srt").is_file())

    def test_deliver_falls_back_to_symlink_when_hardlinks_are_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, _, video = build_project(base)
            output = base / "delivery"
            with patch(
                "subtitle_cli.deliver.os.link",
                side_effect=OSError(errno.EXDEV, "cross-device link"),
            ):
                report = deliver_project(project, output)
            delivered = output / "Lesson One.mp4"
            self.assertTrue(delivered.is_symlink())
            self.assertEqual(delivered.resolve(), video.resolve())
            self.assertEqual(report["titles"][0]["video"], "symlinked")

    def test_relocate_moves_video_subtitles_and_process_files_into_two_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, title, video = build_project(base)
            output = base / "delivery"
            meta = base / "process"
            report = deliver_project(
                project, output, process=meta, video_mode="move", relocate=True
            )

            self.assertFalse(video.exists())
            self.assertFalse(project.exists())
            self.assertTrue(report["project_removed"])
            self.assertEqual(report["process"], str(meta.resolve()))
            self.assertTrue((output / "Lesson One.mp4").is_file())
            self.assertTrue((output / "Lesson One.en.srt").is_file())
            self.assertTrue((output / "Lesson One.zh.srt").is_file())
            self.assertEqual(
                sorted(path.name for path in output.iterdir()),
                ["Lesson One.en.srt", "Lesson One.mp4", "Lesson One.zh.srt"],
            )
            self.assertTrue((meta / "batch-status.json").is_file())
            self.assertTrue((meta / "batch-report.md").is_file())
            self.assertTrue((meta / "delivery.json").is_file())
            self.assertTrue((meta / "Lesson One" / "Lesson One.qa.json").is_file())
            self.assertTrue((meta / "Lesson One" / "status.json").is_file())
            self.assertTrue(
                (meta / "Lesson One" / ".state" / "cache.json").is_file()
            )
            self.assertFalse((meta / "Lesson One" / "Lesson One.en.srt").exists())

    def test_copy_and_none_video_modes(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, _, video = build_project(base)
            copied = base / "copied"
            report = deliver_project(project, copied, video_mode="copy")
            self.assertEqual(report["titles"][0]["video"], "copied")
            self.assertFalse(
                os.path.samefile(video, copied / "Lesson One.mp4")
            )
            self.assertTrue(video.exists())

            subtitles_only = base / "subtitles-only"
            report = deliver_project(project, subtitles_only, video_mode="none")
            self.assertEqual(report["titles"][0]["video"], "not placed")
            self.assertFalse((subtitles_only / "Lesson One.mp4").exists())
            self.assertTrue((subtitles_only / "Lesson One.en.srt").is_file())

    def test_deliver_uses_batch_status_when_source_stamp_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, title, video = build_project(base)
            (title / "Lesson One.source.json").unlink()
            output = base / "delivery"
            report = deliver_project(project, output)
            self.assertEqual(report["titles"][0]["video"], "linked")
            self.assertTrue(os.path.samefile(video, output / "Lesson One.mp4"))

    def test_deliver_keeps_nested_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project = base / "Batch.subtitles"
            video = base / "videos" / "Section" / "Talk.mp4"
            video.parent.mkdir(parents=True)
            video.write_bytes(b"video")
            title = project / "Section" / "Talk"
            title.mkdir(parents=True)
            text = render([Cue(500, 1800, "Hi.")], "srt")
            for language in ("en", "zh"):
                (title / f"Talk.{language}.srt").write_text(text, encoding="utf-8")
            (title / "Talk.source.json").write_text(
                json.dumps([str(video.resolve())]), encoding="utf-8"
            )
            output = base / "delivery"
            deliver_project(project, output, relocate=True)
            self.assertTrue(
                os.path.samefile(video, output / "Section" / "Talk.mp4")
            )
            delivered = output / "Section" / "Talk.en.srt"
            self.assertTrue(delivered.is_file())
            self.assertFalse((title / "Talk.en.srt").exists())
            self.assertTrue((title / "Talk.source.json").is_file())

    def test_missing_video_reports_failure_but_still_delivers_subtitles(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, title, video = build_project(base)
            video.unlink()
            output = base / "delivery"
            with self.assertRaises(SubtitleError) as result:
                deliver_project(project, output)
            self.assertIn("Lesson One", str(result.exception))
            self.assertTrue((output / "Lesson One.en.srt").is_file())
            self.assertFalse((output / "Lesson One.mp4").exists())
            self.assertTrue((title / "Lesson One.qa.json").is_file())
            self.assertIn("video source not found", (project / "delivery.json").read_text())

    def test_deliver_rejects_overlapping_folders_and_orphan_meta(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, _, _ = build_project(base)
            with self.assertRaises(SubtitleError):
                deliver_project(project, project / "delivery")
            meta = base / "process"
            with self.assertRaises(SubtitleError):
                deliver_project(project, base / "delivery", process=meta)
            with self.assertRaises(SubtitleError):
                deliver_project(
                    project, base / "delivery", process=meta, relocate=False
                )
            with self.assertRaises(SubtitleError):
                deliver_project(project, base / "delivery", process=base / "delivery", relocate=True)

    def test_deliver_rejects_a_folder_that_is_already_a_clean_delivery(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, _, _ = build_project(base)
            output = base / "library"
            deliver_project(project, output, relocate=True, process=base / "process")
            with self.assertRaises(SubtitleError) as result:
                deliver_project(output, base / "again")
            self.assertIn("Nothing to deliver", str(result.exception))

    def test_cli_deliver_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project, _, _ = build_project(base)
            output = base / "library"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with (
                patch.object(
                    sys,
                    "argv",
                    ["subtitle", "deliver", str(project), "-o", str(output)],
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                code = main()
            self.assertEqual(code, 0, stderr.getvalue())
            self.assertEqual(stdout.getvalue().strip(), str(output.resolve()))
            self.assertTrue((output / "Lesson One.en.srt").is_file())
            self.assertIn("Delivery summary: 1/1", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
