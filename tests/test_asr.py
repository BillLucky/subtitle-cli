import builtins
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from subtitle_cli.asr import audio_cache_path, capture, extract_audio
from subtitle_cli.core import SubtitleError


class AsrInitializationTests(unittest.TestCase):
    def initialize_with_error(self, error: ImportError) -> str:
        original_import = builtins.__import__

        def import_module(name, *args, **kwargs):
            if name == "numpy":
                return ModuleType("numpy")
            if name == "mlx_qwen3_asr":
                raise error
            return original_import(name, *args, **kwargs)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("builtins.__import__", side_effect=import_module),
            self.assertRaises(SubtitleError) as result,
        ):
            root = Path(directory)
            media = root / "sample.wav"
            media.touch()
            capture(media, root)
        return str(result.exception)

    def test_missing_dependency_suggests_installing_asr(self):
        message = self.initialize_with_error(ModuleNotFoundError("mlx_qwen3_asr"))
        self.assertIn("uv sync", message)
        self.assertIn("--extra mlx", message)

    def test_runtime_failure_preserves_gpu_diagnostic(self):
        message = self.initialize_with_error(ImportError("No Metal device available"))
        self.assertIn("Local ASR could not initialize", message)
        self.assertIn("No Metal device available", message)
        self.assertNotIn("Install local ASR", message)
