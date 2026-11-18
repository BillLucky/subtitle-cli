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
