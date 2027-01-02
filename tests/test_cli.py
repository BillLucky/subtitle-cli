import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

from subtitle_cli.cli import main


PROJECT = Path(__file__).resolve().parents[1]
SKILL_RUNNER = PROJECT / "skills" / "subtitle-studio" / "scripts" / "subtitle.py"


class CliTests(unittest.TestCase):
    def test_version_uses_installed_package_metadata(self):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["subtitle", "--version"]),
            contextlib.redirect_stdout(output),
            self.assertRaises(SystemExit) as result,
        ):
            main()
        self.assertEqual(result.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"subtitle {version('subtitle-cli')}")

    def test_skill_runner_preserves_relative_paths_outside_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            source = PROJECT / "examples" / "sample.en.srt"
            (target / "source.srt").write_bytes(source.read_bytes())
            result = subprocess.run(
                [sys.executable, str(SKILL_RUNNER), "convert", "source.srt", "result.vtt"],
                cwd=directory,
                env={**os.environ, "SUBTITLE_CLI_PROJECT": str(PROJECT)},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((target / "result.vtt").read_text().startswith("WEBVTT"))

    def test_translate_keeps_source_cue_and_reports_when_llm_keeps_failing(self):
        import json

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "demo.en.srt"
            source.write_text(
                "1\n00:00:00,500 --> 00:00:01,800\nHello there.\n", encoding="utf-8"
            )
            config = root / "config.toml"
            config.write_text(
                '[llm]\nbase_url = "http://localhost:9/v1"\nmodel = "m"\n',
                encoding="utf-8",
            )
            output = root / "out"
            stderr = io.StringIO()
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "subtitle",
                        "translate",
                        str(source),
                        "--source",
                        "en",
                        "--name",
                        "demo",
                        "--config",
                        str(config),
                        "-o",
                        str(output),
                    ],
                ),
                patch("subtitle_cli.translate.request", return_value="{}"),
                contextlib.redirect_stderr(stderr),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = main()
            self.assertEqual(code, 0)
            self.assertIn("Hello there.", (output / "demo.zh.srt").read_text())
            process = output.with_name(output.name + ".process")
            report = json.loads((process / "demo.qa.json").read_text())
            self.assertEqual(report["untranslated"][0]["text"], "Hello there.")
            self.assertTrue((process / ".state").is_dir())
            self.assertFalse(any(path.suffix == ".json" for path in output.iterdir()))
            self.assertIn("kept in source language", stderr.getvalue())

    def test_run_links_video_beside_subtitles_and_keeps_process_files_separate(self):
        from subtitle_cli.core import Cue

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / "talk.mp4"
            video.write_bytes(b"video-bytes")
            delivery = root / "out" / "talk"
            stdout = io.StringIO()
            stderr = io.StringIO()
            transcript = {"language": "en", "duration_ms": 2000, "parts": []}
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "subtitle",
                        "run",
                        str(video),
                        "--source",
                        "en",
                        "--original-only",
                        "-o",
                        str(delivery),
                    ],
                ),
                patch("subtitle_cli.cli.capture", return_value=transcript),
                patch(
                    "subtitle_cli.cli.segment",
                    return_value=[Cue(500, 1800, "Hello.")],
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                code = main()
            self.assertEqual(code, 0, stderr.getvalue())
            process = delivery.with_name(delivery.name + ".process")
            self.assertTrue((delivery / "talk.en.srt").is_file())
            self.assertTrue((delivery / "talk.mp4").is_file())
            self.assertTrue(os.path.samefile(video, delivery / "talk.mp4"))
            self.assertFalse(any(path.suffix == ".json" for path in delivery.iterdir()))
            self.assertTrue((process / "talk.qa.json").is_file())
            self.assertTrue((process / ".state").is_dir())
            self.assertEqual(stdout.getvalue().strip(), str((delivery / "talk.en.srt").resolve()))
            self.assertIn("Video: linked", stderr.getvalue())

    def test_help_is_friendly_and_includes_examples(self):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["subtitle", "--help"]),
            contextlib.redirect_stdout(output),
            self.assertRaises(SystemExit) as result,
        ):
            main()
        self.assertEqual(result.exception.code, 0)
        text = output.getvalue()
        self.assertIn("subtitle .", text)
        self.assertIn("What you get by default", text)
        self.assertIn(".process", text)
        self.assertIn("examples", text.lower())

        for command in ("run", "make", "deliver", "translate", "convert", "check", "studio"):
            output = io.StringIO()
            with (
                patch.object(sys, "argv", ["subtitle", command, "--help"]),
                contextlib.redirect_stdout(output),
                self.assertRaises(SystemExit),
            ):
                main()
            text = output.getvalue()
            self.assertIn("examples:", text)
            self.assertIn("subtitle ", text)

    def test_no_arguments_prints_help(self):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["subtitle"]),
            contextlib.redirect_stdout(output),
        ):
            code = main()
        self.assertEqual(code, 0)
        self.assertIn("Most of the time one command is enough", output.getvalue())

    def test_skill_runner_reports_an_invalid_project_override(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(SKILL_RUNNER), "--version"],
                env={**os.environ, "SUBTITLE_CLI_PROJECT": directory},
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 2)
        self.assertIn("SUBTITLE_CLI_PROJECT", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
