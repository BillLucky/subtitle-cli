import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from subtitle_cli.core import Cue, SubtitleError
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
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"lesson.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            with patch("subtitle_cli.cli.export_tracks", side_effect=export) as run:
                process(args)
                process(args)
                run.assert_called_once()
            process_root = output.with_name(output.name + ".process")
            stamp = json.loads((process_root / "lesson.source.json").read_text())
            self.assertEqual(stamp[0], str(source.resolve()))
            self.assertEqual(stamp[3], "en")
            self.assertTrue((output / "lesson.en.srt").is_file())
            self.assertTrue((output / "lesson.zh.srt").is_file())
            self.assertFalse((output / "lesson.qa.json").exists())

    def test_folder_continues_after_failure_and_resumes_only_failed_job(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            for name in ("a", "b", "c"):
                (folder / f"{name}.en.srt").write_text(
                    render([Cue(500, 1800, "Hello.")], "srt")
                )
            output = Path(temporary) / "delivery"
            args = SimpleNamespace(
                input=folder,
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
                extract_workers=0,
            )
            called = []
            fail_b = [True]

            def export(job):
                called.append(job.input.name)
                if job.input.name == "b.en.srt" and fail_b[0]:
                    fail_b[0] = False
                    raise SubtitleError("LLM HTTP 403")
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"{job.name}.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            process_root = output.with_name(output.name + ".process")
            with patch("subtitle_cli.cli.export_tracks", side_effect=export):
                with self.assertRaises(SubtitleError) as result:
                    process(args)
                self.assertIn("b", str(result.exception))
                self.assertEqual(called, ["a.en.srt", "b.en.srt", "c.en.srt"])
                summary = json.loads((process_root / "batch-status.json").read_text())
                self.assertEqual(summary["complete"], 2)
                self.assertEqual(summary["failed"], 1)
                self.assertEqual(summary["failures"][0]["name"], "b")
                self.assertEqual(summary["output"], str(output.resolve()))
                self.assertEqual(summary["process"], str(process_root.resolve()))
                failed = json.loads(
                    (process_root / "b" / "status.json").read_text()
                )
                self.assertEqual(failed["state"], "failed")
                self.assertEqual(failed["error"], "LLM HTTP 403")
                self.assertIn("finished", failed)
                self.assertIn("seconds", failed)
                self.assertEqual(
                    [job["state"] for job in summary["jobs"]],
                    ["complete", "failed", "complete"],
                )
                self.assertEqual(
                    [job["process"] for job in summary["jobs"]],
                    [
                        str((process_root / "a").resolve()),
                        str((process_root / "b").resolve()),
                        str((process_root / "c").resolve()),
                    ],
                )
                self.assertEqual(
                    {job["output"] for job in summary["jobs"]}, {str(output.resolve())}
                )

                called.clear()
                with patch("subtitle_cli.cli.export_tracks", side_effect=export):
                    process(args)
                self.assertEqual(called, ["b.en.srt"])
                summary = json.loads((process_root / "batch-status.json").read_text())
                self.assertEqual(summary["complete"], 3)
                self.assertEqual(summary["failed"], 0)
                self.assertEqual(
                    json.loads((process_root / "b" / "status.json").read_text())["state"],
                    "complete",
                )

    def test_batch_status_is_live_and_records_job_timing_and_cues(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            for name in ("a", "b"):
                (folder / f"{name}.en.srt").write_text(
                    render([Cue(500, 1800, "Hello.")], "srt")
                )
            output = Path(temporary) / "delivery"
            args = SimpleNamespace(
                input=folder,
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
                extract_workers=0,
            )
            during = {}
            process_root = output.with_name(output.name + ".process")

            def export(job):
                during[job.name] = json.loads(
                    (process_root / "batch-status.json").read_text()
                )
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"{job.name}.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            with patch("subtitle_cli.cli.export_tracks", side_effect=export):
                process(args)

            first = during["a"]
            self.assertEqual(
                (first["complete"], first["running"], first["pending"]),
                (0, 1, 1),
            )
            self.assertEqual(
                [job["state"] for job in first["jobs"]],
                ["running", "pending"],
            )
            self.assertIn("started", first["jobs"][0])
            second = during["b"]
            self.assertEqual(
                (second["complete"], second["running"], second["pending"]),
                (1, 1, 0),
            )
            done = second["jobs"][0]
            self.assertEqual(done["state"], "complete")
            self.assertEqual(done["cues"], 1)
            self.assertIn("started", done)
            self.assertIn("finished", done)
            self.assertIn("seconds", done)

            summary = json.loads((process_root / "batch-status.json").read_text())
            self.assertEqual(
                (summary["complete"], summary["running"], summary["pending"]),
                (2, 0, 0),
            )
            status = json.loads((process_root / "a" / "status.json").read_text())
            self.assertEqual(status["state"], "complete")
            self.assertEqual(status["cues"], 1)
            self.assertIn("finished", status)
            self.assertGreaterEqual(status["seconds"], 0)

    def test_running_job_records_stage_and_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            (folder / "a.en.srt").write_text(
                render([Cue(500, 1800, "Hello.")], "srt")
            )
            output = Path(temporary) / "delivery"
            args = SimpleNamespace(
                input=folder,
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
                extract_workers=0,
            )
            seen = {}
            process_root = output.with_name(output.name + ".process")

            def export(job):
                job.emit("Translation en→zh: 120/480 cues")
                seen["status"] = json.loads(
                    (job.process / "status.json").read_text()
                )
                seen["batch"] = json.loads(
                    (process_root / "batch-status.json").read_text()
                )
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"{job.name}.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            with patch("subtitle_cli.cli.export_tracks", side_effect=export):
                process(args)
            self.assertEqual(seen["status"]["stage"], "translate")
            self.assertEqual(
                (seen["status"]["value"], seen["status"]["total"], seen["status"]["unit"]),
                (120, 480, "cues"),
            )
            running = [job for job in seen["batch"]["jobs"] if job["state"] == "running"]
            self.assertEqual(running[0]["stage"], "translate")
            self.assertEqual(running[0]["value"], 120)
            self.assertEqual(
                json.loads((process_root / "a" / "status.json").read_text())["state"],
                "complete",
            )

    def test_folder_writes_markdown_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            (folder / "a.en.srt").write_text(
                render([Cue(500, 1800, "Hello.")], "srt")
            )
            output = Path(temporary) / "delivery"
            args = SimpleNamespace(
                input=folder,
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
                extract_workers=0,
            )

            process_root = output.with_name(output.name + ".process")

            def export(job):
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"{job.name}.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )
                job.process.mkdir(parents=True, exist_ok=True)
                (job.process / f"{job.name}.qa.json").write_text(
                    json.dumps(
                        {
                            "cues_per_track": 1,
                            "tracks": {
                                "en": {"layout": [], "fast": [1], "brief": []},
                                "zh": {"layout": [], "fast": [], "brief": [1]},
                            },
                            "untranslated": [],
                        }
                    )
                )

            with patch("subtitle_cli.cli.export_tracks", side_effect=export):
                process(args)
            report = (process_root / "batch-report.md").read_text()
            self.assertIn("| # | Job | State |", report)
            self.assertIn("| 1 | a | complete |", report)
            self.assertIn("Review these cues", report)

    def test_duration_formatter(self):
        from subtitle_cli.make import _duration

        self.assertEqual(_duration(-1), "0s")
        self.assertEqual(_duration(9), "9s")
        self.assertEqual(_duration(125), "2m05s")
        self.assertEqual(_duration(3_900), "1h05m")

    def test_folder_prefetches_audio_before_heavy_job(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            for name in ("a", "b"):
                (folder / f"{name}.mp4").touch()
            output = Path(temporary) / "delivery"
            args = SimpleNamespace(
                input=folder,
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
                extract_workers=2,
            )
            extracted = []

            def fake_audio_path(state, media, **kwargs):
                return state / "audio" / f"{media.stem}.wav"

            def fake_extract(media, state, **kwargs):
                target = state / "audio" / f"{media.stem}.wav"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"wav")
                extracted.append(media.stem)
                return target

            def export(job):
                state = job.process / ".state"
                self.assertTrue((state / "audio" / f"{job.name}.wav").is_file())
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"{job.name}.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            with (
                patch(
                    "subtitle_cli.make.transcript_cache_path",
                    side_effect=lambda state, media, **kwargs: state
                    / "asr"
                    / "missing.json",
                ),
                patch(
                    "subtitle_cli.make.audio_cache_path",
                    side_effect=fake_audio_path,
                ),
                patch(
                    "subtitle_cli.make.extract_audio", side_effect=fake_extract
                ),
                patch("subtitle_cli.cli.export_tracks", side_effect=export),
            ):
                process(args)
            self.assertEqual(sorted(extracted), ["a", "b"])


    def test_folder_groups_video_with_subtitles_and_keeps_metadata_apart(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            video = folder / "a.mp4"
            video.write_bytes(b"video-bytes")
            output = Path(temporary) / "library"
            process_root = output.with_name(output.name + ".process")
            args = SimpleNamespace(
                input=folder,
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
                extract_workers=0,
                video_mode="link",
            )

            def export(job):
                job.output.mkdir(parents=True, exist_ok=True)
                for language in ("en", "zh"):
                    (job.output / f"{job.name}.{language}.srt").write_text(
                        render([Cue(500, 1800, "Hello.")], "srt")
                    )

            with patch("subtitle_cli.cli.export_tracks", side_effect=export):
                process(args)

            delivered = output / "a.mp4"
            self.assertTrue(delivered.is_file())
            self.assertTrue(os.path.samefile(video, delivered))
            self.assertTrue((output / "a.en.srt").is_file())
            self.assertTrue((output / "a.zh.srt").is_file())
            self.assertEqual(
                sorted(path.name for path in output.iterdir()),
                ["a.en.srt", "a.mp4", "a.zh.srt"],
            )
            self.assertTrue((process_root / "a" / "a.source.json").is_file())
            self.assertTrue((process_root / "a" / "status.json").is_file())
            self.assertTrue((process_root / "batch-status.json").is_file())
            self.assertTrue((process_root / "batch-report.md").is_file())
            summary = json.loads((process_root / "batch-status.json").read_text())
            self.assertEqual(summary["jobs"][0]["video"], "linked")
            self.assertEqual(summary["output"], str(output.resolve()))

    def test_make_rejects_overlapping_folders_and_video_move(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "input"
            folder.mkdir()
            video = folder / "a.mp4"
            video.write_bytes(b"video")
            base = dict(
                input=folder,
                output=Path(temporary) / "library",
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
                extract_workers=0,
            )
            with self.assertRaises(SubtitleError) as result:
                process(SimpleNamespace(**base, video_mode="move"))
            self.assertIn("deliver --video-mode move", str(result.exception))
            with self.assertRaises(SubtitleError) as result:
                process(
                    SimpleNamespace(
                        **{**base, "output": folder / "in-place"},
                        video_mode="link",
                    )
                )
            self.assertIn("Output folder must be outside the input folder", str(result.exception))
            with self.assertRaises(SubtitleError) as result:
                process(
                    SimpleNamespace(
                        **{
                            **base,
                            "process": Path(temporary) / "library" / "state",
                        }
                    )
                )
            self.assertIn("Process folder must be outside the output folder", str(result.exception))
            with self.assertRaises(SubtitleError) as result:
                process(
                    SimpleNamespace(
                        **{
                            **base,
                            "process": folder / "state",
                        }
                    )
                )
            self.assertIn("Process folder must be outside the input folder", str(result.exception))

    def test_legacy_project_is_upgraded_in_place_and_resumed_without_reprocessing(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            videos = base / "videos"
            videos.mkdir()
            video = videos / "lesson.mp4"
            video.write_bytes(b"video-bytes")
            project = base / "videos.subtitles"
            title = project / "lesson"
            title.mkdir(parents=True)
            text = render([Cue(500, 1800, "Hello.")], "srt")
            for language in ("en", "zh"):
                (title / f"lesson.{language}.srt").write_text(text, encoding="utf-8")
            (title / "lesson.qa.json").write_text(json.dumps({"tracks": {}}))
            stat = video.stat()
            (title / "lesson.source.json").write_text(
                json.dumps(
                    [
                        str(video.resolve()),
                        stat.st_size,
                        stat.st_mtime_ns,
                        "auto",
                        ["srt"],
                        [],
                        "",
                        "unused",
                        "unused",
                        0,
                    ]
                )
            )
            (title / "status.json").write_text(json.dumps({"state": "complete"}))
            (title / ".state").mkdir()
            (title / ".state" / "cache.json").write_text("{}")
            (project / "batch-status.json").write_text(
                json.dumps(
                    {
                        "jobs": [
                            {"name": "lesson", "output": str(title), "input": str(video)}
                        ]
                    }
                )
            )
            (project / "batch-report.md").write_text("# old report\n")
            process_root = base / "videos.subtitles.process"
            args = SimpleNamespace(
                input=videos,
                output=project,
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
                extract_workers=0,
            )
            with patch(
                "subtitle_cli.cli.export_tracks",
                side_effect=AssertionError("completed legacy job should not run again"),
            ):
                process(args)
            self.assertTrue((project / "lesson.en.srt").is_file())
            self.assertTrue((project / "lesson.zh.srt").is_file())
            self.assertTrue(os.path.samefile(video, project / "lesson.mp4"))
            self.assertFalse((project / "lesson").exists())
            self.assertTrue((process_root / "lesson" / "lesson.qa.json").is_file())
            self.assertTrue((process_root / "lesson" / "lesson.source.json").is_file())
            self.assertTrue((process_root / "lesson" / "status.json").is_file())
            self.assertTrue((process_root / "lesson" / ".state" / "cache.json").is_file())
            self.assertTrue((process_root / "batch-status.json").is_file())
            self.assertTrue((process_root / "batch-report.md").is_file())
            self.assertFalse(
                any(
                    path.suffix == ".json"
                    for path in project.rglob("*")
                    if path.is_file()
                )
            )


if __name__ == "__main__":
    unittest.main()
