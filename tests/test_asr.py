import builtins
import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import numpy  # noqa: F401 - import before patch.dict(sys.modules) restores the snapshot

from subtitle_cli.asr import audio_cache_path, capture, extract_audio, language_code
from subtitle_cli.core import SubtitleError


def write_audio(path: Path, seconds: int = 104) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16_000)
        handle.writeframes(b"\x00\x10" * (seconds * 16_000))


def fake_asr_module(transcribe):
    module = ModuleType("mlx_qwen3_asr")
    module.transcribe = transcribe
    return patch.dict(sys.modules, {"mlx_qwen3_asr": module})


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

    def test_language_code_normalizes_names_and_codes(self):
        self.assertEqual(language_code("English"), "en")
        self.assertEqual(language_code("zh"), "zh")
        self.assertIsNone(language_code(""))
        self.assertIsNone(language_code(None))


class AsrLanguageDetectionTests(unittest.TestCase):
    def run_capture(self, responses, source=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wav = root / "audio.wav"
            write_audio(wav)
            media = root / "sample.mp4"
            media.write_bytes(b"media")
            calls = []

            def transcribe(samples, *, language=None, **kwargs):
                calls.append(language)
                return responses(language, len(calls))

            module = ModuleType("mlx_qwen3_asr")
            module.transcribe = transcribe
            progress = []
            with (
                patch.dict(sys.modules, {"mlx_qwen3_asr": module}),
                patch(
                    "subtitle_cli.asr.resolve_model",
                    side_effect=lambda model, offline: model,
                ),
                patch("subtitle_cli.asr.extract_audio", return_value=wav),
            ):
                transcript = capture(
                    media, root, source=source, progress=progress.append
                )
            parts = []
            for path in sorted((root / "asr").glob("*/*.json")):
                if path.name != "transcript.json":
                    parts.append(json.loads(path.read_text(encoding="utf-8")))
            return transcript, calls, progress, parts

    def test_chunk_without_language_is_retried_after_later_chunk_detects_it(self):
        def responses(language, call):
            if language is None and call == 1:
                return SimpleNamespace(
                    text="hello world",
                    language="",
                    segments=[{"text": "hello", "start": 0.0, "end": 0.5}],
                    truncated=False,
                )
            if language is None and call == 2:
                return SimpleNamespace(
                    text="second part",
                    language="English",
                    segments=[{"text": "second", "start": 0.12, "end": 0.6}],
                    truncated=False,
                )
            return SimpleNamespace(
                text="hello world",
                language="English",
                segments=[{"text": "hello", "start": 0.0, "end": 0.5}],
                truncated=False,
            )

        transcript, calls, progress, parts = self.run_capture(responses)
        self.assertEqual(calls, [None, None, "English"])
        self.assertEqual(transcript["language"], "en")
        self.assertEqual(
            [part["text"] for part in transcript["parts"]],
            ["hello world", "second part"],
        )
        self.assertEqual(transcript["parts"][0]["language"], "en")
        self.assertEqual(
            transcript["parts"][0]["words"],
            [{"text": "hello", "start": 0.0, "end": 0.5}],
        )
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(part["language"] == "en" for part in parts))
        self.assertTrue(any("deferring" in line for line in progress))

    def test_undetected_language_everywhere_asks_for_source(self):
        def responses(language, call):
            return SimpleNamespace(
                text="hello world",
                language="",
                segments=[{"text": "hello", "start": 0.0, "end": 0.5}],
                truncated=False,
            )

        with self.assertRaises(SubtitleError) as context:
            self.run_capture(responses)
        self.assertIn("--source", str(context.exception))

    def test_forced_source_retries_chunk_without_word_timestamps(self):
        def responses(language, call):
            if call == 1:
                return SimpleNamespace(
                    text="hello world",
                    language="English",
                    segments=[],
                    truncated=False,
                )
            return SimpleNamespace(
                text="hello world",
                language="English",
                segments=[{"text": "hello", "start": 0.0, "end": 0.5}],
                truncated=False,
            )

        transcript, calls, progress, parts = self.run_capture(
            responses, source="en"
        )
        self.assertEqual(calls, ["English", "English", "English"])
        self.assertEqual(transcript["language"], "en")
        self.assertEqual(transcript["parts"][0]["words"][0]["text"], "hello")
