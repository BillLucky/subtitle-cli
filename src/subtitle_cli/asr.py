from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import wave
from pathlib import Path

from .core import LANGUAGE_CODES, LANGUAGES, SubtitleError, write_json
from .layout import kept

MODEL = "Qwen/Qwen3-ASR-1.7B"
ALIGNER = "Qwen/Qwen3-ForcedAligner-0.6B"
SAMPLE_RATE = 16_000
CHUNK_SECONDS = 95
CACHE_VERSION = 1


def resolve_model(model: str, offline: bool) -> str:
    from huggingface_hub import try_to_load_from_cache

    path = Path(model).expanduser()
    if path.is_dir():
        return str(path.resolve())
    config = try_to_load_from_cache(model, "config.json")
    if isinstance(config, str):
        snapshot = Path(config).parent
        index = snapshot / "model.safetensors.index.json"
        if index.is_file():
            shards = set(
                json.loads(index.read_text(encoding="utf-8"))["weight_map"].values()
            )
            complete = bool(shards) and all(
                (snapshot / name).is_file() for name in shards
            )
        else:
            complete = any(snapshot.glob("*.safetensors")) and all(
                weight.is_file() for weight in snapshot.glob("*.safetensors")
            )
        if complete:
            return str(snapshot)
    if offline:
        raise SubtitleError(f"Model is missing from the local cache: {model}")
    return model


def audio_chunks(audio):
    import numpy as np

    total = audio.getnframes()
    start = 0
    step = SAMPLE_RATE // 10
    while start < total:
        end = min(total, start + CHUNK_SECONDS * SAMPLE_RATE)
        if total - end < 8 * SAMPLE_RATE:
            end = total
        if end < total:
            left = end - 4 * SAMPLE_RATE
            audio.setpos(left)
            window = np.frombuffer(audio.readframes(8 * SAMPLE_RATE), dtype="<i2")
            energy = np.mean(
                np.square(window.astype(np.float32).reshape(-1, step)), axis=1
            )
            distance = np.abs(np.arange(len(energy)) - 39.5)
            score = np.log1p(energy) + distance * 0.025
            end = left + int(np.argmin(score)) * step + step // 2
        yield start, end
        start = end


def remove_context_echo(transcript: dict, context: str) -> dict:
    """Drop prompt phrases at the end of a chunk when they have no word timing."""
    terms = {
        "".join(char.lower() for char in item if kept(char))
        for item in context.replace(";", ",").split(",")
        if item.strip()
    }
    if not terms:
        return transcript
    parts = []
    removed = 0
    for part in transcript["parts"]:
        words = part["words"]
        end = len(words)
        while end:
            last = words[end - 1]
            if last["start"] != last["end"]:
                break
            first = end - 1
            while (
                first
                and words[first - 1]["start"]
                == last["start"]
                == words[first - 1]["end"]
            ):
                first -= 1
            if len(words[first:end]) < 4:
                break
            suffix = ""
            cut = end
            for index in range(end - 1, first - 1, -1):
                suffix = words[index]["text"].lower() + suffix
                if suffix in terms:
                    cut = index
                    suffix = ""
            if cut != first:
                break
            end = cut
        if end != len(words):
            text = part["text"]
            retained = sum(len(word["text"]) for word in words[:end])
            positions = [index for index, char in enumerate(text) if kept(char)]
            aligned = "".join(word["text"] for word in words)
            if aligned != "".join(text[index] for index in positions):
                parts.append(part)
                continue
            text = text[: positions[retained]] if retained else ""
            part = {**part, "text": text.rstrip(), "words": words[:end]}
            removed += len(words) - end
        parts.append(part)
    return {**transcript, "parts": parts, "context_echo_words_removed": removed}


def capture(
    media: Path,
    state: Path,
    *,
    source: str | None = None,
    model: str = MODEL,
    aligner: str = ALIGNER,
    context: str = "",
    audio_track: int = 0,
    duration: float | None = None,
    offline: bool = False,
    progress=print,
) -> dict:
    try:
        from importlib.metadata import version

        import numpy as np
        from mlx_qwen3_asr import transcribe
    except ModuleNotFoundError as exc:
        raise SubtitleError(
            "Install local ASR with: uv sync --python 3.12 --extra mlx"
        ) from exc
    except ImportError as exc:
        raise SubtitleError(f"Local ASR could not initialize: {exc}") from exc

    media = media.resolve(strict=True)
    stat = media.stat()
    model = resolve_model(model, offline)
    aligner = resolve_model(aligner, offline)
    signature = [
        CACHE_VERSION,
        version("mlx-qwen3-asr"),
        str(media),
        stat.st_size,
        stat.st_mtime_ns,
        source,
        model,
        aligner,
        context,
        audio_track,
        duration,
    ]
    key = hashlib.sha256(json.dumps(signature).encode()).hexdigest()[:20]
    cache = state / "asr" / key
    complete = cache / "transcript.json"
    if complete.exists():
        progress("ASR: reusing completed transcript")
        return json.loads(complete.read_text(encoding="utf-8"))

    progress("FFmpeg: extracting 16 kHz mono audio")
    with tempfile.TemporaryDirectory(prefix="subtitle-audio-") as tmp:
        wav = Path(tmp) / "audio.wav"
        command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(media)]
        if duration is not None:
            command += ["-t", str(duration)]
        command += [
            "-map",
            f"0:a:{audio_track}",
            "-vn",
            "-af",
            "aresample=async=1:first_pts=0",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(wav),
        ]
        subprocess.run(command, check=True)
        parts = []
        language = source
        with wave.open(str(wav), "rb") as audio:
            duration_ms = round(audio.getnframes() * 1000 / SAMPLE_RATE)
            for index, (start, end) in enumerate(audio_chunks(audio), start=1):
                saved = cache / f"{index:04d}.json"
                lo, hi = start / SAMPLE_RATE, end / SAMPLE_RATE
                label = f"ASR {index}: {lo:.1f}–{hi:.1f}s / {duration_ms / 1000:.1f}s"
                if saved.exists():
                    progress(label + " (cached)")
                    part = json.loads(saved.read_text(encoding="utf-8"))
                else:
                    progress(label)
                    audio.setpos(start)
                    samples = np.frombuffer(audio.readframes(end - start), dtype="<i2")
                    part = {
                        "start": lo,
                        "end": hi,
                        "text": "",
                        "words": [],
                        "language": language,
                    }
                    if np.max(np.abs(samples.astype(np.int32))) > 16:
                        result = transcribe(
                            samples.astype(np.float32) / 32768,
                            model=model,
                            forced_aligner=aligner,
                            language=LANGUAGES.get(language),
                            context=context,
                            return_timestamps=True,
                        )
                        detected = language or LANGUAGE_CODES.get(
                            result.language.lower()
                        )
                        if result.truncated:
                            raise SubtitleError(
                                f"ASR output was truncated at {lo:.1f}s"
                            )
                        if result.text.strip() and detected is None:
                            raise SubtitleError(
                                f"Unsupported detected language: {result.language}. Use --source to override."
                            )
                        if result.text.strip() and not result.segments:
                            raise SubtitleError(
                                f"No word timestamps for speech at {lo:.1f}s"
                            )
                        part.update(
                            text=result.text,
                            words=result.segments or [],
                            language=detected,
                        )
                    write_json(saved, part)
                if part["text"].strip():
                    language = part["language"]
                parts.append(part)

    end_stat = media.stat()
    if (stat.st_size, stat.st_mtime_ns) != (end_stat.st_size, end_stat.st_mtime_ns):
        raise SubtitleError("The input media changed during transcription")
    if not any(part["words"] for part in parts):
        raise SubtitleError("No speech with word timestamps was found")
    transcript = {"language": language, "duration_ms": duration_ms, "parts": parts}
    write_json(complete, transcript)
    return transcript
