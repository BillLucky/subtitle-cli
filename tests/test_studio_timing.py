import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from subtitle_cli.core import SubtitleError
from subtitle_cli.studio_timing import inspect_timing


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required"
)
class StudioTimingTests(unittest.TestCase):
    def test_variable_rate_and_offset_preserve_actual_frame_positions(self):
        # Ten frames at 10 fps, then five at 5 fps. The container starts at 5 s.
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "two-shots.mkv"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=96x64:r=10:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=white:s=96x64:r=5:d=1",
                    "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                    "-map",
                    "[v]",
                    "-c:v",
                    "ffv1",
                    "-fps_mode",
                    "vfr",
                    "-output_ts_offset",
                    "5",
                    str(file),
                ],
                check=True,
                timeout=15,
            )
            timing = inspect_timing(file)
            self.assertEqual(
                timing["frames"],
                list(range(0, 1000, 100)) + list(range(1000, 2000, 200)),
            )
            self.assertEqual(timing["cuts"], [1000])
            with patch("subtitle_cli.studio_timing._MAX_FRAMES", 10):
                with self.assertRaisesRegex(SubtitleError, "at most 10 video frames"):
                    inspect_timing(file)

    def test_audio_only_has_an_actionable_error(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "audio.wav"
            with wave.open(str(file), "wb") as output:
                output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                output.writeframes(bytes(1600))
            with self.assertRaisesRegex(SubtitleError, "no video frames"):
                inspect_timing(file)
