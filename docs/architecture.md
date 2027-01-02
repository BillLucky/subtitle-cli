# Architecture and technical notes

[English](architecture.md) · [简体中文](architecture.zh-CN.md) · [CLI handbook](cli.md) · [Project README](../README.md)

This document describes how Subtitle Studio is put together, how folder jobs are scheduled, where work is cached, and how failures and resumption are handled. The [CLI handbook](cli.md) remains the reference for user-facing options.

## Goals

- Produce separate, time-aligned English and Simplified Chinese subtitle tracks from media or existing subtitles.
- Keep speech recognition and optional translation on the local machine.
- Make long jobs resumable at chunk, batch, and file granularity.
- Use the CPU, disk, and GPU without letting a batch job exhaust a laptop.
- Provide a local browser studio for review, delivery checks, and handoff.

## Module map

| Module | Responsibility |
| --- | --- |
| `src/subtitle_cli/cli.py` | Argument parsing, `run`/`translate` orchestration, output lock, track rendering and QA report |
| `src/subtitle_cli/make.py` | File/folder planning, two-lane scheduler, audio prefetch pool, per-job `status.json`, batch summary, failure isolation |
| `src/subtitle_cli/deliver.py` | Clean playback layout: pair videos with matching subtitles, video link/copy/move/none, process-file separation, `delivery.json` |
| `src/subtitle_cli/asr.py` | Audio extraction and cache, MLX Qwen3-ASR capture in 95-second chunks, transcript cache, prompt-echo cleanup |
| `src/subtitle_cli/layout.py` | Display-width measurement, token cleanup, ASR timing repairs, cue segmentation (dynamic programming), line wrapping |
| `src/subtitle_cli/translate.py` | Chat Completions client, terminology-aware batch translation, response validation/repair, translation cache, split-and-cache fallback |
| `src/subtitle_cli/formats.py` | SRT/WebVTT/TXT parsing and rendering, timeline validation, layout/speed warning counters |
| `src/subtitle_cli/core.py` | Language table, `Cue`, `SubtitleError`, atomic writes |
| `src/subtitle_cli/studio_*.py` | Loopback editor server, quality profiles, split/reflow helpers, timing analysis, review handoff |
| `src/subtitle_cli/studio/` | Browser UI (vanilla JS/CSS) |
| `scripts/batch_subtitles.py` | Optional manifest queue for curated file lists; retries each video and stops at the first permanent failure |
| `scripts/follow_batch_logs.py` | Mirrors a detached batch's logs into one timestamped `live.log` |
| `scripts/install_global.py` | Links `~/.local/bin/subtitle` to this checkout's virtual environment |

## Processing pipeline

```text
subtitle INPUT
  │
  ├─ make.discover()        media / language-marked subtitles, recursively
  ├─ complete()?            source stamp + matching pair -> Already complete
  │
  ├─ prefetch pool (CPU)    ffmpeg -> .state/audio/<key>.wav  (bounded, nice -n 10)
  │
  └─ heavy lane (serial, one job at a time)
       ├─ output lock       .state/lock (flock, non-blocking)
       ├─ run:              ASR chunks (GPU) -> transcript.json -> segment()
       ├─ translate:        read SRT/VTT cues
       ├─ translation       batched Chat Completions calls -> translation cache
       ├─ validate()        cue ranges, ordering, matching timelines
       └─ export            <name>.<lang>.<fmt>, <name>.qa.json, <name>.source.json, status.json
```

### Speech recognition

- `asr.py` extracts 16 kHz mono PCM with FFmpeg (`aresample=async=1:first_pts=0`), then splits audio into ~95-second chunks aligned near low-energy boundaries.
- Chunks are transcribed and word-aligned with Qwen3-ASR-1.7B and Qwen3-ForcedAligner-0.6B through MLX on Apple Silicon. Each chunk result is cached immediately as `0001.json`, `0002.json`, … so an interrupted transcription resumes at the next unfinished chunk.
- If a reply contains text but no usable language tag (the model occasionally omits it on the opening chunk), the chunk is deferred rather than failed: once a later chunk reveals the language, the deferred chunk is retried with that language forced, aligned, and cached. Only if no chunk yields a supported language does the job stop and ask for an explicit `--source`.
- The transcript signature includes the media path, size and modification time, source language, resolved model and aligner paths, context, audio track, and duration. Cached transcripts are reused only when the whole signature matches.
- Prefetched audio lives at `.state/audio/<key>.wav`, keyed by media identity, audio track, and duration. It is reused by the heavy lane and removed after `transcript.json` is written; a retained WAV after an interruption avoids extracting again on the next run.

### Layout and wrapping

- `layout.py` repairs noisy aligner output before segmentation: repeated words collapsed onto one timestamp are redistributed over their available span, and a single token wider than two subtitle lines is split into timed sub-words.
- Cue segmentation is a dynamic-programming cut over word boundaries using display width (a full-width Han character is two columns), line limits, and duration limits.
- Mixed-script text may wrap between wide characters; only an unspaced overlong token uses character-level fallback, while spaced prose keeps word boundaries. A cue that still cannot be laid out raises `Cannot lay out speech near Ns`.
- After cutting, short cues borrow the following silence up to their reading-time target (24 display columns per second, minimum 850 ms), capped at the next cue's start and at `MAX_DURATION`. This never overlaps cues or moves speech.

### Translation

- `translate.py` sends 24-cue batches with neighboring dialogue, cue durations, and terminology context to `<base_url>/chat/completions`.
- Results are validated against requested IDs, normalized, and wrapped. Oversize drafts trigger a correction round and, if needed, a `shorten` request; a batch that still fails is split in half recursively.
- Successful sub-batch results are written back to the parent batch cache, so a resumed run reuses them instead of retrying the same group. Smart quotes used as JSON string delimiters are repaired before parsing.
- If one cue still fails validation after splitting and the `shorten` request, it keeps its source text, is recorded in `translations/untranslated.<source>-<target>.json` and in `.qa.json`, and the job completes. The fallback is not cached and a parent batch containing it is not cached, so a rerun retries it. Connection and transient errors still fail the job.
- Cache keys depend on the prompt version, endpoint, model, thinking/JSON-mode settings, source and target languages, and the full cue payload (text, timing, neighbors, context).
- Configuration is loaded from `--config`, else `$XDG_CONFIG_HOME/subtitle-cli/config.toml` (`~/.config` by default), with `SUBTITLE_LLM_*` environment variables overriding individual keys. Non-transient HTTP errors name the request URL, model, and config origin (file path plus any overridden keys) without echoing credentials.

### Studio

`studio_server.py` binds only to the loopback address and serves the static editor. The browser keeps drafts, glossary, and undo history for the current project. Quality profiles, reflow, split suggestions, timing tools, review versions, and comments operate on captions and project JSON; no media or captions leave the machine. Project JSON is the handoff format.

## Scheduling and resource model (folder runs)

Folder jobs use two lanes:

1. **Prefetch pool (parallel, CPU/disk):** up to `--extract-workers` FFmpeg processes extract audio for upcoming media jobs. The default is `max(2, min(4, CPU count // 4))`, capped at 8; `0` disables prefetch. Extraction commands run with `nice -n 10` when available. The lookahead window is `workers + 1`, so disk use stays bounded to a few pending WAV files.
2. **Heavy lane (serial, GPU):** ASR and translation run one file at a time. Both compete for the same Metal GPU (MLX recognition and a local LLM server), and loading multiple ASR/LLM jobs concurrently risks memory pressure and swap. Translation already parallelizes batches inside a job through `[llm] workers` (1–4, default 1; 2 is a good value for local servers started with decode concurrency).

Jobs with a cached transcript or a completed pair do not trigger prefetch. The scheduler waits for a job's prefetch before starting it; if prefetch failed, the heavy lane retries extraction itself. Extracted audio is deleted once the transcript completes, so the next prefetch can refill the window.

Typical tuning:

- Default auto workers on an M4 Pro (14 cores) is 3 extraction workers, enough to overlap audio extraction with ASR/translation without competing for GPU.
- On a memory- or disk-constrained machine, pass `--extract-workers 1` or `0`; the heavy lane still works.
- For a local translation server, keep `[llm] workers = 2` unless the server advertises higher safe decode concurrency.
- For a remote translation endpoint, keeping the heavy lane serial remains the safe default; the extraction overlap still applies.

## Delivery layout and process separation

`make` optimises for processing: each title gets its own folder with tracks, JSON reports, `status.json`, and `.state/`. Players and media servers instead look for subtitles beside the video with a matching stem and a language tag (`Lesson One.mp4`, `Lesson One.en.srt`, `Lesson One.zh.srt`). `deliver.py` bridges the two shapes without re-encoding or re-segmenting anything:

- **Discovery:** it scans the project for subtitle files named `<name>.<language>.<format>` (`srt` or `vtt`) and reads the source video from `<name>.source.json` (first item), falling back to `batch-status.json`. Relative subfolders are preserved in the delivery folder.
- **Video placement:** `--video-mode link` (default) hard-links each source video into the delivery folder and falls back to a symlink when hard links fail (for example across filesystems); `copy` duplicates it; `move` renames it (cross-device copy plus replace) and refuses to overwrite a different file; `none` skips videos. Hard links share inodes with the originals, so no extra disk space is used and the source folder stays untouched until the user deletes it or chooses `move`.
- **Subtitles and process files:** by default subtitles are copied and the project is untouched. With `--relocate`, subtitles move into the delivery folder; with `--meta DIR`, every remaining JSON report, status file, log, and `.state/` directory moves into a separate process folder, and emptied title/project folders are removed. `delivery.json` records every action, failure, and whether the project was removed. Destination collisions, overlapping folders, and `--meta` without `--relocate` are rejected before any file changes.
- **Batch integration:** `make --deliver DIR` runs the same non-destructive delivery step after a batch ends; it accepts `link`, `copy`, or `none` so source videos are never relocated before the batch is verified.

## Failure isolation and resumption

### Per-job state

- `<output>/<name>/status.json`: `running`, `complete`, `failed`, or `interrupted`, with start/finish timestamps, elapsed seconds, cue count for completed jobs, input, output, error message, and while running the current `stage`/`value`/`total`/`unit`.
- `<output>/batch-status.json`: live batch counts (`complete`, `failed`, `running`, `pending`, `interrupted`), failure list, and each job's state with timing, cue and stage/progress fields.
- `<output>/batch-report.md`: Markdown review table for folder runs (state, duration, cues, fast/brief counts per track, untranslated cues, errors). It is rewritten atomically after the plan is created and after every job state transition, so a killed process still leaves an accurate snapshot. See [Operating long batches](operations.md) for a field reference and field lessons.
- `<name>.source.json` (from `make`): source identity and options used for the completion check.
- `.state/lock`: per-output `flock`; a second writer fails with `Another run is writing`.

A failed job does not stop the rest of the folder. The scheduler records the error, continues with remaining files, prints a summary, and exits `1` after all jobs have been attempted. Each completed job logs its cue count and elapsed time (`[i/N] Complete: … (547 cues, 16m48s)`). Rerunning the same command skips completed pairs and retries pending, failed, or interrupted jobs using their cached ASR chunks and translation batches. An interrupt (Ctrl+C) writes `interrupted` for the active job, keeps cached chunks/batches and any prefetched WAV, and exits `130`.

### Exit statuses

| Status | Meaning |
| --- | --- |
| `0` | Success, including `check` with warnings |
| `1` | Input, timing, model, translation, file error, or one or more failed folder jobs |
| `2` | Command-line usage error |
| `130` | Interrupted; cached work remains |

## Testing and verification

- Unit tests run without GPU or network: `uv run --no-sync python -m unittest discover -s tests -v` (79 tests).
- `make` tests use a mocked heavy lane to verify failure isolation, live `batch-status.json` updates with timing/cue/stage fields, resume-skip behavior, audio prefetch readiness, the Markdown report, and `--deliver`; `deliver` tests verify hard links, symlink fallback, copy/move/none modes, two-folder relocation, metadata separation, nested folders, missing sources, path validation, and the CLI command; `asr` tests verify audio cache reuse, the bounded FFmpeg command, and deferred retry of chunks whose reply lacks a language tag; `translate` tests verify configuration origin reporting, HTTP error diagnostics, untranslated fallback, and full-gap cue extension.
- Browser JavaScript syntax check: `node --check src/subtitle_cli/studio/app.js`.
- Real ASR smoke test after environment changes: `uv sync --locked --extra mlx` and run a short `--duration 5 --offline --original-only` job on sample media.

## Extension points

- **New source/target language:** add it to `LANGUAGES` in `core.py` and keep prompt/format tests green.
- **New subtitle format:** add parsing/rendering and warning rules in `formats.py`, then extend `select_formats`.
- **Scheduling policy:** `make.AudioPrefetcher` and `make.process` are the single place for lane limits and prefetch policy; keep heavy GPU stages serial unless the backend exposes a safe concurrency limit.
- **Translation backend:** Chat Completions remains the contract; any local or hosted server implementing `/chat/completions` works, with optional `json_mode` and `qwen_thinking` settings.
