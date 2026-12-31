import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from subtitle_cli.asr import remove_context_echo
from subtitle_cli.core import Cue, SubtitleError
from subtitle_cli.formats import (
    protect_dialogue_prefix,
    quality,
    read_cues,
    render,
    validate,
)
from subtitle_cli.layout import segment, wrap
from subtitle_cli.translate import (
    TranslationResponseError,
    load_config,
    parse_response,
    request,
    translate,
)


class SubtitleTests(unittest.TestCase):
    def test_export_round_trip_at_hour_boundary(self):
        cues = [
            Cue(3_599_000, 3_600_040, "Research & development"),
            Cue(3_600_040, 3_602_030, "<test> 人工智能"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for fmt in ("srt", "vtt"):
                path = Path(directory) / f"test.{fmt}"
                path.write_text(render(cues, fmt), encoding="utf-8")
                self.assertEqual(read_cues(path), cues)

    def test_structural_errors_are_detected(self):
        for later in (Cue(999, 2000, "Overlaps"), Cue(1000, 1000, "Zero duration")):
            with self.assertRaises(SubtitleError):
                validate([Cue(0, 1000, "Earlier"), later])

    def test_segmentation_preserves_punctuation_and_does_not_overlap(self):
        text = "We earned $500. Then we reinvested it in the business, because we wanted to grow."
        names = "We earned 500 Then we reinvested it in the business because we wanted to grow".split()
        rows = [
            {"text": name, "start": i * 0.4, "end": i * 0.4 + 0.44}
            for i, name in enumerate(names)
        ]
        cues = segment(
            {
                "language": "en",
                "duration_ms": 12_000,
                "parts": [{"start": 2, "end": 12, "text": text, "words": rows}],
            }
        )
        self.assertTrue(cues[0].text.endswith("$500."))
        self.assertEqual(" ".join(" ".join(cue.text.split()) for cue in cues), text)
        self.assertGreaterEqual(cues[0].start, 2000)
        validate(cues, 12_000)
        self.assertFalse(quality(cues)["layout"])

    def test_overlong_aligned_word_at_end_of_media_is_bounded(self):
        transcript = {
            "language": "en",
            "duration_ms": 15_000,
            "parts": [
                {
                    "start": 0,
                    "end": 15,
                    "text": "Bye bye.",
                    "words": [
                        {"text": "Bye", "start": 0, "end": 9.44},
                        {"text": "bye", "start": 9.44, "end": 9.44},
                    ],
                }
            ],
        }
        cues = segment(transcript)
        self.assertEqual(" ".join(cue.text for cue in cues), "Bye bye.")
        self.assertLessEqual(cues[0].end - cues[0].start, 6_500)
        validate(cues, transcript["duration_ms"])

    def test_long_cjk_token_in_english_transcript_wraps_without_layout_warning(self):
        token = "サービスメニュースポーツとかコンサートのチケット"
        transcript = {
            "language": "en",
            "duration_ms": 5_000,
            "parts": [
                {
                    "start": 0,
                    "end": 5,
                    "text": token,
                    "words": [{"text": token, "start": 0.5, "end": 1.4}],
                }
            ],
        }
        cues = segment(transcript)
        self.assertEqual("".join(cue.text.replace("\n", "") for cue in cues), token)
        validate(cues, transcript["duration_ms"])
        self.assertFalse(quality(cues)["layout"])

    def test_overlong_single_asr_token_is_split_across_cues(self):
        token = "あ" * 60
        transcript = {
            "language": "en",
            "duration_ms": 5_000,
            "parts": [
                {
                    "start": 0,
                    "end": 5,
                    "text": token,
                    "words": [{"text": token, "start": 0.5, "end": 3.0}],
                }
            ],
        }
        cues = segment(transcript)
        self.assertGreater(len(cues), 1)
        self.assertEqual("".join(cue.text.replace("\n", "") for cue in cues), token)
        validate(cues, transcript["duration_ms"])
        self.assertFalse(quality(cues)["layout"])

    def test_unbroken_latin_token_gets_a_two_line_fallback(self):
        token = "a" * 60
        transcript = {
            "language": "en",
            "duration_ms": 5_000,
            "parts": [
                {
                    "start": 0,
                    "end": 5,
                    "text": token,
                    "words": [{"text": token, "start": 0.2, "end": 1.4}],
                }
            ],
        }
        cues = segment(transcript)
        self.assertEqual("".join(cue.text.replace("\n", "") for cue in cues), token)
        self.assertEqual(len(cues[0].text.splitlines()), 2)
        validate(cues, transcript["duration_ms"])
        self.assertFalse(quality(cues)["layout"])

    def test_spaced_text_is_not_broken_mid_word_when_no_boundary_fits(self):
        text = (
            "It's free and packed with essential expressions that you'll use "
            "on a daily basis."
        )
        self.assertIsNone(wrap(text, "en"))

    def test_collapsed_repeated_asr_tail_is_respread_into_valid_cues(self):
        phrase = ["I'm", "learning", "Japanese", "with", "JapanesePod101com"]
        tokens = phrase * 12
        text = " ".join(tokens)
        rows = [{"text": token, "start": 10.0, "end": 10.0} for token in tokens]
        rows[-1]["end"] = 20.0
        transcript = {
            "language": "en",
            "duration_ms": 30_000,
            "parts": [
                {"start": 0, "end": 30, "text": text, "words": rows},
            ],
        }
        cues = segment(transcript)
        joined = " ".join(" ".join(cue.text.split()) for cue in cues)
        self.assertEqual("".join(joined.split()), "".join(" ".join(tokens).split()))
        validate(cues, transcript["duration_ms"])
        self.assertFalse(quality(cues)["layout"])

    def test_cjk_wrap_preserves_text(self):
        text = "我们每个月都把营业收入和成本分开记录，每个月都会计算广告支出。"
        wrapped = wrap(text, "zh", lexical=False)
        self.assertIsNotNone(wrapped)
        self.assertEqual(wrapped.replace("\n", ""), text)
        self.assertFalse(quality([Cue(0, 3500, wrapped)])["layout"])

    def test_untimed_prompt_echo_removed_but_real_speech_preserved(self):
        words = [
            {"text": "Hello", "start": 0, "end": 0.4},
            *[
                {"text": term, "start": 3, "end": 3}
                for term in ("The", "Diary", "of", "a", "CEO")
            ],
        ]
        original = {"parts": [{"text": "Hello. The Diary of a CEO.", "words": words}]}
        cleaned = remove_context_echo(original, "The Diary of a CEO")
        self.assertEqual(cleaned["context_echo_words_removed"], 5)
        self.assertEqual(cleaned["parts"][0]["text"], "Hello.")
        self.assertEqual(len(original["parts"][0]["words"]), 6)
        self.assertEqual(
            remove_context_echo(original, "a different title")["parts"],
            original["parts"],
        )

    def test_chinese_dialogue_is_not_read_as_a_speaker_label(self):
        self.assertEqual(protect_dialogue_prefix("我就只说：", "zh"), "我就只说:")
        self.assertEqual(
            protect_dialogue_prefix("但脑子里在想：\n为什么？", "zh"),
            "但脑子里在想:\n为什么？",
        )

    def test_translation_requires_exact_ids(self):
        duplicate = '{"translations":[{"id":1,"text":"一"},{"id":1,"text":"二"}]}'
        with self.assertRaises(TranslationResponseError):
            parse_response(duplicate, [1, 2])
        reordered = '{"translations":[{"id":2,"text":"二"},{"id":1,"text":"一"}]}'
        self.assertEqual(parse_response(reordered, [1, 2]), ["一", "二"])

    def test_translation_accepts_a_single_fenced_json_object(self):
        fenced = '```json\n{"translations":[{"id":8,"text":"一，"}]}\n```'
        self.assertEqual(parse_response(fenced, [8]), ["一，"])
        with self.assertRaises(TranslationResponseError):
            parse_response("Explanation\n" + fenced, [8])

    def test_translation_accepts_smart_quotes_as_json_delimiters(self):
        smart_open = '{"translations": [{"id": 2401, "text": “我应该能赶过来，”你可能听不清每个音节，"}]}'
        self.assertEqual(
            parse_response(smart_open, [2401]),
            ["“我应该能赶过来，”你可能听不清每个音节，"],
        )
        smart_pair = '{"translations": [{"id": 2, "text": “你好”}]}'
        self.assertEqual(parse_response(smart_pair, [2]), ["“你好”"])

    def test_split_translation_saves_parent_batch_cache_for_resume(self):
        cues = [Cue(0, 1000, "Alpha."), Cue(1000, 2000, "Beta.")]
        settings = {"base_url": "http://localhost/v1", "model": "example"}

        def respond(_settings, messages, _limit):
            payload = json.loads(messages[-1]["content"])
            items = payload["cues"]
            if len(items) > 1:
                return '{"translations": []}'
            item = items[0]
            return json.dumps(
                {"translations": [{"id": item["id"], "text": f"译{item['id']}"}]},
                ensure_ascii=False,
            )

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("subtitle_cli.translate.request", side_effect=respond) as request,
        ):
            first = translate(
                cues, "en", "zh", settings, Path(directory), progress=lambda _: None
            )
            calls = request.call_count
            second = translate(
                cues, "en", "zh", settings, Path(directory), progress=lambda _: None
            )
            self.assertEqual(request.call_count, calls)
        self.assertEqual([cue.text for cue in first], ["译1", "译2"])
        self.assertEqual(second, first)

    def test_long_translation_gets_rewritten_without_moving_cue(self):
        cues = [Cue(120, 4100, "Advertising went up, and there is still no profit.")]
        settings = {"base_url": "http://localhost/v1", "model": "example"}
        long = json.dumps({"translations": [{"id": 1, "text": "publicité " * 14}]})
        short = json.dumps(
            {"variants": ["La publicité coûte plus cher. Toujours aucun bénéfice."]}
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            patch(
                "subtitle_cli.translate.request", side_effect=[long, long, long, short]
            ) as request,
        ):
            result = translate(
                cues, "en", "fr", settings, Path(directory), progress=lambda _: None
            )
            self.assertEqual((result[0].start, result[0].end), (120, 4100))
            self.assertFalse(quality(result)["layout"])
            retry_payload = json.loads(request.call_args_list[1].args[1][-1]["content"])
            self.assertIn("1", retry_payload["oversize_drafts_to_shorten"])
            self.assertEqual(request.call_count, 4)

    def test_translation_cache_does_not_change_timing(self):
        cues = [Cue(420, 1950, "No profit yet.")]
        settings = {"base_url": "http://localhost/v1", "model": "example"}
        response = json.dumps(
            {"translations": [{"id": 1, "text": "Noch kein Gewinn."}]}
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            patch(
                "subtitle_cli.translate.request",
                return_value=response,
            ) as request,
        ):
            for _ in range(2):
                result = translate(
                    cues, "en", "de", settings, Path(directory), progress=lambda _: None
                )
                self.assertEqual(result, [Cue(420, 1950, "Noch kein Gewinn.")])
            request.assert_called_once()


    def test_short_cue_uses_following_silence_for_reading_time(self):
        text = "Good morning everyone. Next."
        names = ["Good", "morning", "everyone", "Next"]
        rows = [
            {"text": "Good", "start": 0, "end": 0.1},
            {"text": "morning", "start": 0.1, "end": 0.2},
            {"text": "everyone", "start": 0.2, "end": 0.3},
            {"text": "Next", "start": 9.0, "end": 9.4},
        ]
        cues = segment(
            {
                "language": "en",
                "duration_ms": 10_000,
                "parts": [{"start": 0, "end": 10, "text": text, "words": rows}],
            }
        )
        self.assertEqual(len(cues), 2)
        self.assertGreaterEqual(cues[0].end, 900)
        self.assertLessEqual(cues[0].end, cues[1].start)
        validate(cues, 10_000)

    def test_untranslatable_single_cue_falls_back_to_source(self):
        cues = [Cue(0, 1000, "Alpha.")]
        settings = {"base_url": "http://localhost/v1", "model": "example"}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("subtitle_cli.translate.request", return_value="{}") as request,
        ):
            first = translate(
                cues, "en", "zh", settings, Path(directory), progress=lambda _: None
            )
            calls = request.call_count
            report = json.loads(
                (Path(directory) / "untranslated.en-zh.json").read_text()
            )
            self.assertEqual(first, [Cue(0, 1000, "Alpha.")])
            self.assertEqual(report["cues"][0]["id"], 1)
            self.assertEqual(report["cues"][0]["text"], "Alpha.")
            self.assertEqual(calls, 3)
            translate(
                cues, "en", "zh", settings, Path(directory), progress=lambda _: None
            )
            self.assertEqual(request.call_count, calls + 3)


class TranslateConfigDiagnosticsTests(unittest.TestCase):
    def test_load_config_reports_origin_and_env_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text(
                '[llm]\nbase_url = "http://localhost/v1"\nmodel = "m"\napi_key = "secret"\n',
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ", {"SUBTITLE_LLM_MODEL": "override"}, clear=True
            ):
                settings = load_config(path)
        self.assertEqual(settings["model"], "override")
        self.assertEqual(
            settings["_config"], f"{path} (environment override: model)"
        )
        self.assertNotIn("secret", settings["_config"])

    def test_http_error_names_endpoint_model_and_config(self):
        settings = {
            "base_url": "http://localhost:8001/v1",
            "model": "local-model",
            "_config": "/tmp/config.toml",
        }
        error = urllib.error.HTTPError(
            "http://localhost:8001/v1/chat/completions", 403, "Forbidden", {}, None
        )
        with patch("subtitle_cli.translate.urllib.request.urlopen", side_effect=error):
            with self.assertRaises(SubtitleError) as result:
                request(settings, [], 10)
        message = str(result.exception)
        self.assertIn(
            "LLM HTTP 403 from http://localhost:8001/v1/chat/completions", message
        )
        self.assertIn("model local-model", message)
        self.assertIn("config /tmp/config.toml", message)


if __name__ == "__main__":
    unittest.main()
