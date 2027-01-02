# Subtitle Studio

[English](README.md) · [简体中文](README.zh-CN.md) · [Releases](https://github.com/BillLucky/subtitle-cli/releases) · [Apache-2.0](LICENSE)

Local subtitle studio for bilingual delivery: transcribe video and audio with on-device speech recognition, translate into synchronized English and Simplified Chinese tracks through any Chat Completions endpoint (including a local LLM), review the result in a browser waveform editor, and validate it against delivery specs before export.

![Subtitle Studio showing video playback, waveform, and paired caption editing](docs/images/studio.png)

## Highlights

- **Two aligned files, not one stacked track.** Every job writes `<name>.en.srt` and `<name>.zh.srt` with identical cue boundaries, ready for players, editors, and 100LS-style learning/native-language tracks. Ten languages are supported (`zh`, `en`, `ja`, `ko`, `es`, `fr`, `de`, `it`, `pt`, `ru`); a source in another language is kept as its own track too.
- **Local-first speech recognition.** Qwen3-ASR-1.7B and Qwen3-ForcedAligner-0.6B run through MLX on Apple Silicon. `--offline` requires cached weights, `--source` pins the spoken language, and `--source auto` detects it per file.
- **Bring your own translator.** Works with a hosted Chat Completions API or a local model server. Configure once in `~/.config/subtitle-cli/config.toml`, pass `--config`, or use environment variables.
- **Resumable by default.** Completed ASR chunks and translation batches are cached under `.state/`. Press Ctrl+C, rerun the same command, and the job continues where it stopped.
- **Built for real batches.** `subtitle /path/to/folder` plans a resumable batch: upcoming audio extractions run in parallel on the CPU while recognition and translation share one serial GPU lane. A failed file is recorded and skipped so the rest can finish; rerun the same command to retry it from its cache. `scripts/batch_subtitles.py` remains available for manifest-driven queues.
- **Review and deliver in one place.** Waveform editing, shared text and timing edits, split/merge previews, undo that survives reloads, glossary replacements, reading-speed and line-width checks, custom delivery profiles, frame-stepping timing tools, and file-based review handoff.
- **Playback-ready results by default.** Every run pairs each video with language-tagged subtitles of the same stem (`<name>.mp4`, `<name>.en.srt`, `<name>.zh.srt`) in one playback folder, so VLC, IINA, mpv, Plex, and Jellyfin load both tracks automatically, while JSON reports, status files, and caches go to a sibling `.process` folder. Videos are hard-linked by default (no extra disk space, original untouched), or can be copied or left out.

## Requirements

| Use case | Needs |
| --- | --- |
| Speech recognition (`run`, `make`, `subtitle video.mp4`) | macOS on Apple Silicon, FFmpeg (`ffmpeg` and `ffprobe` on `PATH`), and `uv sync --locked --extra mlx` |
| Editing, translating, converting, or checking existing subtitles | Python 3.11+ with `uv sync --locked`; macOS or Linux (the CLI uses Unix file locking; Windows is not supported) |
| Translation | A configured Chat Completions endpoint, local or remote |

## Quick start

### 1. Install

```sh
git clone https://github.com/BillLucky/subtitle-cli.git
cd subtitle-cli
uv sync --locked --extra mlx          # omit --extra mlx if you only work with existing subtitles
python3 scripts/install_global.py     # links ~/.local/bin/subtitle -> this checkout
subtitle --version
```

`install_global.py` creates a symlink to this checkout's `.venv/bin/subtitle`; keep the checkout in place and run `uv sync --locked` after pulling updates. If `~/.local/bin` is not on `PATH`, add it or use `uv run --no-sync subtitle` inside the repository.

### 2. Tell it how to translate

Save `~/.config/subtitle-cli/config.toml` (or pass a private file with `--config`):

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"   # API root; /chat/completions is appended
model = "your-served-model-name"
workers = 2                             # 1-4 parallel batches
json_mode = true                        # request a JSON object response
# qwen_thinking = false                 # only for endpoints that support it
```

The server must implement `POST <base_url>/chat/completions`. A local model works too, for example an MLX server on `http://127.0.0.1:8001/v1`. If the endpoint requires a key, set `SUBTITLE_LLM_API_KEY` in your environment; `SUBTITLE_LLM_BASE_URL` and `SUBTITLE_LLM_MODEL` override the TOML values. Source-only transcription (`--original-only`) needs no translation configuration.

### 3. Make your first pair

```sh
subtitle video.mp4                         # detect the language, write EN + ZH SRT
subtitle video.mp4 --source en --offline   # explicit language, cached ASR weights only
subtitle "/path/to/lessons"                # process a folder sequentially
```

Forgot an option? `subtitle --help` shows the one-command quick start and default layout, and `subtitle make --help` (or any `COMMAND --help`) lists every option with examples; running `subtitle` without arguments also prints the help.

Check a short excerpt before committing to a long recording. The `run` command supports `--duration`, while `make` and the short `subtitle INPUT` form always process the whole input:

```sh
subtitle run "videos/interview.mkv" --source en --duration 60 -o output/preview
subtitle run "videos/interview.mkv" --source en --config /path/to/config.toml -o output/interview
```

The default result is clean and ready to play: subtitles sit beside the video under the same stem, and process files live in a separate folder.

```text
output/interview/                # delivery folder: video + subtitles only
  interview.mp4                  # hard link to the source video (original untouched, no extra space)
  interview.en.srt               # English track
  interview.zh.srt               # Simplified Chinese track with identical timing
output/interview.process/        # process folder: JSON, status and caches only
  interview.qa.json              # per-track layout, speed, and duration warning counts
  .state/                        # audio prefetch, ASR chunks, translation cache; keep for resumption
```

When translating an existing subtitle (`translate`) there is no video to place, so the delivery folder contains subtitles only. `run`/`translate`/`make` also write `<name>.source.json` in the process folder to remember what was already processed; `--force` regenerates a finished pair. Add `--format srt,vtt,txt` when you also need WebVTT or plain text. Repeat `--also ja` to add target languages. Use `-o DIR` to change the delivery folder and `--process DIR` to change the process folder; `--video-mode copy|none` copies videos instead of linking them, or delivers subtitles only. A folder run also writes `<process>/batch-status.json`, refreshed atomically after every job transition, with per-job state, timestamps, duration, cue count, current stage/progress, and failure details, plus `<process>/batch-report.md` with a review table (reading-speed and short-cue counts per track, untranslated cues, errors).

## Common workflows

| Goal | Command or option |
| --- | --- |
| One video or audio file to EN + ZH | `subtitle video.mp4` or `subtitle make video.mp4` |
| A whole folder, sequential and resumable | `subtitle "/path/to/videos" --offline --config /path/to/config.toml` |
| 60-second preview | `subtitle run video.mkv --source en --duration 60 -o output/preview` |
| Existing English SRT on its original timeline | `subtitle translate episode.en.srt --source en -o output/episode` |
| Another source language | `subtitle run lesson.mp4 --source es` or `subtitle translate lesson.es.srt --source es` |
| Extra target languages | add `--also ja --also fr` |
| Source track only, fully local | `subtitle run video.mp4 --source en --offline --original-only -o output/source` |
| Convert between formats | `subtitle convert episode.en.srt episode.en.vtt` (SRT, VTT, TXT) |
| Validate a paired delivery | `subtitle check episode.en.srt episode.zh.srt` |
| Pair videos with subtitles and split process files | Default: `subtitle .` or `subtitle video.mp4` |
| Custom delivery / process folder | add `-o DIR` / `--process DIR` |
| Copy videos instead of linking / subtitles only | `--video-mode copy` / `--video-mode none` |
| Review, edit, and export | `subtitle studio --media video.mp4 --en episode.en.srt --zh episode.zh.srt` |
| List supported language codes | `subtitle languages` |

## Batch and long-running jobs

### Folder mode

`subtitle "/path/to/videos" --config /path/to/config.toml --offline` scans the folder recursively and plans all files as one batch. If a media file has a matching language-marked subtitle beside it (for example `lesson.en.srt` next to `lesson.mp4`), the subtitle is translated instead of re-transcribing the audio.

Scheduling is resource-aware:

- **Parallel audio prefetch (CPU/disk):** bounded FFmpeg workers extract 16 kHz mono audio for upcoming media jobs ahead of time. The default is `max(2, min(4, CPU cores // 4))` low-priority workers; set `--extract-workers N` to change it (`0` disables prefetch). Prefetched WAVs live under `.state/audio/` and are deleted after their transcript completes (kept after a stop so a rerun does not re-extract).
- **Serial heavy lane (GPU):** speech recognition and translation still run one file at a time, because MLX recognition and a local LLM server share the same GPU/Metal memory. Translation batches inside a job already run with `[llm] workers`.
- **Failures do not block the batch:** if one file fails, its error goes to `<name>/status.json` in the process folder, remaining files continue, and the run finishes with a summary in `<process>/batch-status.json` and exit code `1`.
- **Live, resumable status:** log lines start with `[HH:MM:SS]`; `<process>/batch-status.json` is rewritten after every job transition (start, complete, fail, interrupt) and while a job runs it shows the current `stage` plus `value`/`total` progress. Each completion logs `[i/N] Complete: <file> (547 cues, 16m48s)`. A `SIGTERM` stop is recorded as `interrupted`. Rerun the same command to skip completed pairs and retry failed or interrupted jobs from cache. A single cue that keeps failing translation keeps its source text and is listed under `untranslated` instead of killing the job. See [operating long batches](docs/operations.md) for monitoring snippets and tuning guidance from a real 28-video run.

A finished pair is skipped when its source stamp and matching timecodes still agree; use `--force` after changing the model or configuration. The delivery folder defaults to `<input>.subtitles` next to the input and the process folder to `<input>.subtitles.process`; `-o` and `--process` can point outside the input folder.

To resume, rerun the same command. Completed pairs are skipped, failed or interrupted jobs are retried from their cached ASR chunks and translation batches, and pending jobs continue. Keep the process folder's `.state/` directory until you no longer need to resume.

### Why delivery and process folders are separated

Every run produces two folders automatically:

```text
videos.subtitles/                 # delivery folder: videos + subtitles, drag into a player
  Lesson One.mp4                  # hard link to the source video; the original stays put
  Lesson One.en.srt
  Lesson One.zh.srt
  Lesson Two.mp4
  Lesson Two.en.srt
  Lesson Two.zh.srt
videos.subtitles.process/         # process folder: JSON, status, reports and caches
  batch-status.json
  batch-report.md
  Lesson One/
    Lesson One.qa.json
    Lesson One.source.json
    status.json
    .state/
```

- Running `subtitle .` inside a video folder creates `<folder>.subtitles/` and `<folder>.subtitles.process/` next to it; `subtitle video.mp4` creates `video.subtitles/` and `video.subtitles.process/`. Players only auto-load subtitles that share the folder and stem with the video, so the delivery folder holds no JSON. VLC, IINA, mpv, Plex, and Jellyfin load `.en.srt` and `.zh.srt` as two selectable tracks.
- Videos are hard-linked by default (`--video-mode link`): no extra disk space, originals untouched, with a symbolic-link fallback when hard links are unavailable (for example across filesystems). `--video-mode copy` duplicates videos and `--video-mode none` delivers subtitles only. To move original videos into the delivery folder, use `subtitle deliver ... --video-mode move` (below).
- Projects from 0.7 and earlier (a `.subtitles` workspace with per-title folders of subtitles and JSON) are upgraded automatically the next time `subtitle .` runs. You can also organize one explicitly with `subtitle deliver`:

```sh
# Turn an old project into a delivery folder and a process folder (source videos stay put)
subtitle deliver "old.subtitles" -o "library" --process "library.process" --relocate

# Also move the original videos into the delivery folder
subtitle deliver "old.subtitles" -o "library" --process "library.process" \
  --video-mode move --relocate
```

### Manifest queue

For a curated list of files, `scripts/batch_subtitles.py` runs one `subtitle run` job at a time. It records the exact commands, retries a failing video up to 3 times, stops at the first permanent failure, and resumes on the next run. Each manifest item needs an absolute `input` path, a unique path-free `name`, and a `source` language code (or `auto`):

```json
[
  {"input": "/abs/path/lesson-01.mp4", "name": "lesson-01", "source": "en"},
  {"input": "/abs/path/lesson-02.mp4", "name": "lesson-02", "source": "auto"}
]
```

```sh
# Check the generated commands first.
python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --config /path/to/config.toml --offline --dry-run

# Run detached and keep the machine awake (macOS).
caffeinate -i nice -n 10 python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --config /path/to/config.toml --offline
```

- Batch files: `commands.txt` holds the planned commands. A detached launcher can also write `queue.pid` and a batch-level `queue.log`.
- Per-video files: `<name>/process.log`, `<name>/status.json`, `<name>/<name>.qa.json`.
- When the output directory contains `manifest.json` and `queue.pid`, mirror all logs into one timeline:

  ```sh
  python3 scripts/follow_batch_logs.py /path/to/subtitles
  tail -F /path/to/subtitles/live.log
  ```

- `--offline` only requires cached ASR models; translation still calls the configured endpoint.
- To resume, rerun the same manifest with the same output directory. A video whose English and Chinese tracks exist and pass `check` is skipped.
- `check` verifies structure and matching timelines only. Read each `.qa.json` and `batch-report.md`, and review `fast`, `brief`, `layout`, and `untranslated` entries before treating output as a finished delivery. Short cues already borrow following silence up to a comfortable reading time during segmentation.

## Review and deliver in Studio

```sh
subtitle studio --media video.mp4 \
  --en output/interview/interview.en.srt \
  --zh output/interview/interview.zh.srt \
  --title "Interview"
```

Open <http://127.0.0.1:8765>. Without flags, choose **Open files** and select the pair; add media to play captions alongside. Use `--port` for another port. For containers a browser cannot play, make an H.264/AAC preview:

```sh
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 \
  -vf 'scale=-2:480' -c:v libx264 -preset fast -crf 24 \
  -c:a aac -movflags +faststart preview.mp4
```

- Click a cue to jump to it, loop it, drag its edges on the timeline to move both tracks together, or zoom to 5 seconds for fine adjustments.
- Edit either language or the shared timecodes. **Split** cuts both tracks; **Merge…** previews the next cue before merging; **Undo** (or Cmd/Ctrl+Z outside a text field) restores the last 40 applied edits, including after a reload.
- **Needs attention** lists long lines, short cues, and fast reading speeds. **Glossary** stores per-language project terms, previews matches, and applies replacements to a chosen track.
- **Quality check** measures line lengths, reading speeds, and durations by cue. Select an issue, jump to it, and press **N** to step through the same filter. **Save report** downloads the JSON report.

  | Profile | Max lines | EN / ZH columns per line | EN / ZH columns per second | Display time |
  | --- | --- | --- | --- | --- |
  | Standard | 2 | 42 / 42 | 24 / 24 | 0.83–6.5 s |
  | Studio | 2 | 42 / 32 | 20 / 18 | 1–6 s |

  Standard blocks invalid timing and layout violations at export, and reports reading speed and duration as warnings. Studio also blocks export on reading-speed and duration violations. A display column is a width unit; a full-width Han character usually occupies two columns.
- **Reflow** fixes line breaks in the selected cue; **Reflow layouts…** previews the same fix across the file.
- **Timing tools** analyzes video frames, steps with `,` and `.`, snaps to candidate shot cuts, and sets In/Out on both tracks. Pass `--alignment output/interview/.state/asr/<job>/transcript.json` to show selectable word-level ASR timings.
- **Manage delivery profiles** creates reusable named specs (column limits, reading speed, duration bounds, minimum gap) and exchanges them as JSON.
- **Review** exports a portable project JSON containing captions, glossary, profile, comments, and version history. A teammate opens it through **Open files → Open project copy**, attaches the same media, and records comments, a change request, or approval. Approval requires a submitted version, resolved comments, and a passing delivery check.
- **Export** downloads both tracks as a ZIP. Drafts, glossary, and undo history are stored in the browser for that project; reattach picker-selected media after a reload.

## Translation configuration

Start from [examples/config.example.toml](examples/config.example.toml). The default path is `~/.config/subtitle-cli/config.toml` (or `$XDG_CONFIG_HOME/subtitle-cli/config.toml`).

| Setting under `[llm]` | Default | Purpose |
| --- | --- | --- |
| `base_url` | Required | Chat Completions API root, including any `/v1` or gateway prefix |
| `model` | Required | Model identifier accepted by the endpoint |
| `api_key` | Unset | Optional bearer token; prefer `SUBTITLE_LLM_API_KEY` |
| `workers` | `1` | Parallel translation batches, `1`–`4` |
| `json_mode` | `true` | Send `response_format: {"type": "json_object"}`; disable if unsupported |
| `qwen_thinking` | Unset | Sends `chat_template_kwargs.enable_thinking`; only use if supported |

Nonempty `SUBTITLE_LLM_BASE_URL`, `SUBTITLE_LLM_MODEL`, and `SUBTITLE_LLM_API_KEY` environment variables override the TOML values. Translation sends cue text, timing, nearby dialogue, and `--context` to the endpoint; no media leaves the machine. A failed translation ends the job with an error instead of silently writing untranslated text. Batches that still fail parsing or layout checks are split into smaller ones, successful split results are cached back into the parent batch, and local-model replies that use smart quotes as JSON delimiters are repaired automatically. Rerun into the same output directory to reuse the cache.

## Troubleshooting

| Symptom | Next action |
| --- | --- |
| `Configure [llm] base_url and model` | Create the config, pass `--config`, set the environment variables, or use `run --original-only` |
| `Cannot lay out speech near Ns` | Update to the latest release; older builds failed on mixed-script or overlong ASR tokens. Rerun into the same output directory to reuse the cached transcript |
| Some folder jobs failed | Read `<output>/batch-status.json` and the failed job's `status.json`, fix the cause, then rerun the same command; completed jobs are skipped and failed jobs resume from cache |
| `deliver` reports `video source not found` | The source video was moved or deleted; restore it and rerun, or pass `--video-mode none` to deliver subtitles only |
| `deliver` reports `Nothing to deliver` | The folder is already a clean delivery folder with subtitles and videos; it needs no further organization |
| `Local ASR could not initialize` / no Metal device | Run in a normal Apple Silicon desktop session with GPU access; downloading weights again will not help |
| Translation HTTP or connection error | The error line names the request URL, model and config origin; check endpoint, key and network, then rerun into the same output directory |
| Endpoint rejects JSON mode | Set `json_mode = false`; omit `qwen_thinking` unless the endpoint supports it |
| Translation reply unparsable | Repaired automatically when possible; failing batches split and cache their results, so rerun the same command |
| Cached-model error with `--offline` | Allow one online run to download models, or point `--asr-model` and `--aligner` at local directories |
| Wrong language detected | Rerun with the real `--source` code |
| `Another run is writing` | Let the active job finish or use a different output directory; do not remove the lock during a run |
| `Time ranges differ` or overlap error | Fix the source timing or pair tracks with identical cue times |
| `check` passes but warnings remain | `layout`, `fast`, and `brief` are warnings; review flagged cues in Studio before delivery |
| Browser video is blank | Create an H.264/AAC preview and pass it with `--media` |
| Port already in use | Start Studio with another `--port` and open that address |
| `subtitle: command not found` | Add `~/.local/bin` to `PATH` or rerun `python3 scripts/install_global.py` |

## Documentation

- [CLI handbook](docs/cli.md) · [中文 CLI 手册](docs/cli.zh-CN.md) — every option, workflow, output file, exit code, and troubleshooting detail
- [Architecture and technical notes](docs/architecture.md) · [架构与技术说明](docs/architecture.zh-CN.md) — module map, scheduling/resource model, cache keys, and resumption design
- [Operating long batches](docs/operations.md) · [长时间批处理运维](docs/operations.zh-CN.md) — live status files, concurrency tuning, and lessons from a 28-video field run
- [Runnable examples](examples/README.md) — sample aligned subtitles and a credential-free config template
- [Local agent skill](docs/skills.md) — install the maintained `subtitle-studio` skill for Codex-style agents
- [CHANGELOG](CHANGELOG.md) — release history and behavior changes
- [CONTRIBUTING](CONTRIBUTING.md) — development setup, tests, and issue labels

## Scope and limitations

- Local speech recognition requires MLX on Apple Silicon. Editing, translating, and converting existing subtitle files do not.
- Automatic language detection picks one spoken language per file; it does not guarantee per-cue language switching inside a mixed-language recording. Specify `--source` for known material.
- The CLI does not extract embedded subtitle streams or OCR burned-in text. Use `ffprobe`/`ffmpeg` to export a text subtitle first, then run `subtitle translate`. See [Embedded subtitles](docs/cli.md#embedded-subtitles).
- `check` and `*.qa.json` are warnings about timing and layout, not an editorial approval. Review names, numbers, units, negation, and terminology.
- The CLI uses Unix file locking and does not run on Windows. Prefer a receiving platform's delivery spec over the built-in profiles when they differ.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). You may use, modify, and distribute this project, including commercially, provided copyright and license notices are preserved.
