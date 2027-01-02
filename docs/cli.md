# CLI handbook

[English](cli.md) · [简体中文](cli.zh-CN.md) · [Project README](../README.md)

Subtitle Studio turns a video, audio recording, or existing subtitle file into synchronized subtitle tracks. A normal generation or translation job always produces **two separate companion files, English and Simplified Chinese**. For another source language, it also keeps that source track. The two companion files share every cue boundary; they are ready for a player, an editor, or the learning/native-language tracks in 100LS.

This handbook describes the implemented CLI. Use the browser editor for delivery profiles, shared text/timing edits, glossary management, review versions, and a ZIP export of the English/Chinese pair. A single file with both languages stacked together is not a CLI output format.

## Setup and first run

For a global command linked to this checkout, run `python3 scripts/install_global.py` after syncing. The installer uses `~/.local/bin/subtitle` and refuses to replace an unrelated file. With `~/.local/bin` on `PATH`, invoke `subtitle` from any working directory. The link points to this checkout's virtual environment; keep the checkout in place and run `uv sync --locked` after updates.

Run these commands from the repository root. The examples use `uv run --no-sync subtitle`; after activating the project's virtual environment, `subtitle` is equivalent.

```sh
uv sync --locked
uv run --no-sync subtitle --help
uv run --no-sync subtitle --version
uv run --no-sync subtitle languages
```

For local speech recognition, use an Apple Silicon Mac and install the optional MLX dependencies. Install FFmpeg separately and make both `ffmpeg` and `ffprobe` available on `PATH`.

```sh
uv sync --locked --extra mlx
ffmpeg -version
ffprobe -version
```

Python 3.11 or newer is required. The current CLI uses Unix file locking; Windows is not supported. Editing, conversion, validation, and translating an existing subtitle do not require MLX or ASR model weights. Media recognition requires the MLX extra, FFmpeg, and the ASR/aligner models.

Configure translation before a normal `run` or `translate` job. See [Translation configuration](#translation-configuration). To start with a short test:

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --duration 60 --format srt,vtt \
  -o output/interview-preview
```

The first run can download model weights. Review the one-minute result, then process the full recording with a different output directory:

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --format srt,vtt -o output/interview
```

## Automatic file or folder workflow

```sh
subtitle video.mp4
subtitle /path/to/videos --offline
subtitle lesson.en.srt
subtitle make video.mp4 --source en --config /path/to/config.toml
```

`subtitle INPUT` is shorthand for `subtitle make INPUT`. Media uses local ASR with source language detection (`auto`) unless you specify `--source`. A subtitle file needs a recognized final language suffix such as `.en.srt` or `.zh.vtt`; otherwise specify `--source CODE`. When a media file and a matching language-marked subtitle have the same base name in one directory, the subtitle is preferred.

Folder inputs are scanned recursively and planned as one batch. A bounded prefetch pool extracts 16 kHz mono audio for upcoming media files in parallel (`--extract-workers N`, default `max(2, min(4, CPU count // 4))`, `0` disables). Recognition and translation still run one file at a time in a single heavy lane, because both use the GPU/Metal and a local translation server shares that GPU. This overlaps CPU/disk audio extraction with GPU work without oversubscribing the machine, and prefetched audio is deleted once its transcript completes.

By default the output is a clean playback folder plus a separate process folder. A single file writes its delivery folder to a sibling `<input-stem>.subtitles` directory and a folder writes `<folder-name>.subtitles`, preserving relative subfolders; process files go to `<delivery-name>.process` next to it. In the delivery folder the media sits together with same-stem language tracks (for example `interview.mp4`, `interview.en.srt`, `interview.zh.srt`), so players load both tracks automatically. Videos are hard-linked by default (originals untouched, no extra disk space); `--video-mode copy` duplicates them and `--video-mode none` keeps subtitles only. The process folder holds `.qa.json`, `.source.json`, `status.json`, and `.state/` caches. `-o DIR` changes the delivery folder and `--process DIR` changes the process folder; both must be outside the input folder. Rerunning with the same input and output skips a pair only when its source path, size, modification time, processing options, requested formats, and matching timecodes still agree. Use `--force` to regenerate it after changing the translation service or reviewing a result.

If a job fails, the batch records the error in the job's `status.json` inside the process folder, continues with the remaining files, and exits with status `1` after the summary. Rerunning the same command skips completed pairs and retries failed or interrupted ones from their cached ASR chunks and translation batches. `<process>/batch-status.json` lists every job state, timestamps, duration, cue count, and failure messages; it is rewritten atomically after every job transition so progress stays visible while the batch runs. While a job runs, its `status.json` and the matching batch entry also carry `stage` (`extract`, `asr`, `segment`, `translate`) plus `value`, `total`, and `unit` for the current step. Log lines are prefixed with local `[HH:MM:SS]` time, `SIGTERM` records `interrupted`, and each finished job logs `[i/N] Complete: <file> (547 cues, 16m48s)`. Folder runs also write `<process>/batch-report.md` with a review table. See [Operating long batches](operations.md) for monitoring snippets and tuning guidance.

`make` supports `--source`, `--config`, `--context`, `--offline`, `--also`, `--format`, `--asr-model`, `--aligner`, `--audio-track`, `--extract-workers`, `--video-mode`, and `--process`; SRT must be included in `--format`. Delivery and process folders must be outside the input folder. `--offline` only restricts ASR model downloads; translation still calls the configured endpoint. `--video-mode` accepts only `link` (default), `copy`, or `none` and never moves source videos; to relocate originals, run `subtitle deliver --video-mode move` after verifying the batch. Workspaces from 0.7 and earlier (`.subtitles` folders with per-title subtitle and JSON files) are upgraded automatically into a delivery folder plus a process folder. The lower-level `run` and `translate` commands remain available for precise control.

## Choose a workflow

| Your input or goal | Command | Result |
| --- | --- | --- |
| English video or audio | `run INPUT --source en` | Original English and translated Chinese |
| Chinese video or audio | `run INPUT --source zh` | Original Chinese and translated English |
| Another supported spoken language | `run INPUT --source es` | Original Spanish, Chinese, and English |
| Existing source subtitles | `translate INPUT --source en` | Original timing with English and Chinese tracks |
| More target languages | Add `--also ja --also fr` | The usual tracks plus Japanese and French |
| Local source transcription | `run INPUT --original-only` | One source-language track; skips translation |
| Change subtitle format | `convert INPUT OUTPUT` | SRT, WebVTT, or plain text |
| Validate a synchronized pair | `check EN.srt ZH.srt` | Timing validation and layout warning counts |
| Deliver videos beside their subtitles | `deliver PROJECT -o LIBRARY` | Clean playback folder with same-stem language subtitles |
| Review and prepare a delivery | `studio --en EN.srt --zh ZH.srt` | Local browser editor |

`run` accepts media that FFmpeg can decode, including MKV, MP4, WAV, MP3, and M4A when their codecs are supported. It recognizes the selected audio stream. It does not read embedded subtitle streams or recognize text burned into video frames. See [Embedded subtitles](#embedded-subtitles) when you already have a text subtitle stream.

## Practical recipes

### English or Chinese media

```sh
# English recording: preserve English, translate into Simplified Chinese.
uv run --no-sync subtitle run "videos/product interview.mkv" \
  --source en --name interview --format srt,vtt,txt \
  --context "Acme; presenter: Maya; product: Field Notes" \
  -o output/interview

# Chinese recording: preserve Chinese, translate into English.
uv run --no-sync subtitle run "audio/中文访谈.m4a" \
  --source zh --name interview-zh -o output/interview-zh

# Use the second audio stream, counted from zero.
uv run --no-sync subtitle run "videos/multitrack.mkv" \
  --source en --audio-track 1 -o output/multitrack
```

Keep `--context` short and relevant. It supplies names and terminology to recognition and translation. Use `--replace 'old=new'` for a known recognition spelling correction; it applies during source subtitle preparation and leaves the cached raw transcript intact.

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --replace 'Acmey=Acme' --replace 'fieldnotes=Field Notes' \
  -o output/interview
```

### Other languages and additional outputs

```sh
# Spanish source + Chinese + English + Japanese + French.
uv run --no-sync subtitle run "videos/lesson-es.mp4" \
  --source es --also ja --also fr --format srt,vtt \
  -o output/lesson-es

# Let ASR detect the spoken language.
uv run --no-sync subtitle run "audio/recording.wav" -o output/recording
```

Automatic recognition uses the first detected speech language for later chunks of that file. Files in a batch are detected separately, but reliable language switching inside one recording is not guaranteed. For short clips or a known source, specify `--source`. There is no per-speaker language assignment or independent target timeline in the CLI.

### Translate existing subtitles

```sh
uv run --no-sync subtitle translate examples/sample.en.srt \
  --source en -o output/sample

uv run --no-sync subtitle translate examples/sample.zh.srt \
  --source zh --format srt,vtt -o output/sample-zh

uv run --no-sync subtitle translate examples/sample.es.srt \
  --source es --also ja -o output/sample-es
```

These commands use the configured LLM and retain the source file's exact cue timing. They do not run recognition. Set the real language of the input with `--source`; existing subtitles do not support `auto`.

Input must be UTF-8 SRT or WebVTT with nonempty, ordered, nonoverlapping cues. Repair overlapping rolling captions or invalid timecodes before translating them. Plain text has no timeline and cannot be used as subtitle input.

### Source transcription with cached models

```sh
uv run --no-sync subtitle run "videos/interview.mp4" \
  --source en --offline --original-only -o output/source-only
```

`--offline` controls model downloads for ASR and alignment. It does not disable translation requests. Combine it with `--original-only` for a local transcription workflow using weights already on the machine. `--original-only` is the explicit exception to the normal English/Chinese companion output and cannot be combined with `--also`.

Use local model directories if you manage the weights yourself:

```sh
uv run --no-sync subtitle run "audio/recording.wav" \
  --source en --offline --original-only \
  --asr-model "/models/Qwen3-ASR-1.7B" \
  --aligner "/models/Qwen3-ForcedAligner-0.6B" \
  -o output/source-only
```

### Process a selected set of files

The CLI accepts one input per job. A sequential shell loop gives each recording its own default output directory and cache:

```sh
(
  for input in "videos/lesson 1.mp4" "videos/lesson 2.mkv"; do
    uv run --no-sync subtitle run "$input" --source en --format srt,vtt || exit "$?"
  done
)
```

Use distinct output names for files that share a filename stem. Jobs writing to the same output directory cannot run concurrently.

For longer local jobs, `scripts/batch_subtitles.py` reads a JSON manifest and runs one `subtitle run` job at a time. It records all commands, per-video logs, and status files. Each manifest item needs an absolute `input` path, a unique output `name`, and a `source` language:

```json
[{"input": "/path/to/video.mp4", "name": "lesson-01", "source": "en"}]
```

```sh
python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --offline --dry-run
python3 scripts/batch_subtitles.py manifest.json \
  --output /path/to/subtitles --offline
```

Configure translation first. Here `--offline` only requires cached ASR models; translation still uses the configured endpoint. Repeating the command skips pairs that pass timeline validation and resumes after a failure. Check each `.qa.json` as well: valid timelines alone do not certify reading speed or translation quality.

`queue.log` normally updates only when the batch moves to another video. Each current job writes detailed progress to its own `process.log`. For a detached batch that records `queue.pid` in the output directory, start a single log follower:

```sh
python3 scripts/follow_batch_logs.py /path/to/subtitles
tail -F /path/to/subtitles/live.log
```

It starts at the current end of each log, prefixes new lines with local time and job name, and exits with a completion count when the batch process exits.

## Translation configuration

Start from [examples/config.example.toml](../examples/config.example.toml). Save a configuration at `~/.config/subtitle-cli/config.toml`, or pass `--config /path/to/config.toml`. When `XDG_CONFIG_HOME` is set, the default path is `$XDG_CONFIG_HOME/subtitle-cli/config.toml`.

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"
model = "your-model-name"
workers = 1
json_mode = true
# qwen_thinking = false
```

The service must implement the Chat Completions API at `<base_url>/chat/completions`. Set `base_url` to the API root, including a required `/v1` or gateway prefix. HTTP and HTTPS are accepted; URL credentials, query strings, and fragments are rejected.

| Setting under `[llm]` | Default | Purpose |
| --- | --- | --- |
| `base_url` | Required | Chat Completions API root |
| `model` | Required | Model identifier accepted by the endpoint |
| `api_key` | Unset | Optional bearer credential; prefer the environment variable |
| `workers` | `1` | Parallel translation batches; integer from `1` to `4` |
| `json_mode` | `true` | Request `response_format: {type: "json_object"}`; disable if the endpoint does not support it |
| `qwen_thinking` | Unset | When present, send `chat_template_kwargs.enable_thinking`; only use with endpoints that support it |

Nonempty environment variables override the matching TOML values:

```sh
export SUBTITLE_LLM_BASE_URL="http://127.0.0.1:8000/v1"
export SUBTITLE_LLM_MODEL="your-model-name"
# Set SUBTITLE_LLM_API_KEY through your shell or secret manager when required.
```

Translation sends cue text, timing, nearby dialogue, and the supplied terminology context to that endpoint. The endpoint receives no video or audio from the CLI. A reachable local LLM can keep translation on your own machine. A remote endpoint requires network access even when `run --offline` is set. Browser editing, conversion, and validation do not call the LLM.

Each target retains the source cue sequence and millisecond boundaries. Translation uses neighboring dialogue to preserve context while returning one result per cue. It validates model responses, retries transient failures, and caches successful batches. A batch that still cannot pass parsing or layout checks is split into smaller batches; each successful split is written back to its parent batch cache for reuse on a rerun. Local-model replies that use smart quotes as JSON string delimiters are repaired before validation. A failed translation ends the job with an error; it does not substitute untranslated source text as a successful target track. Review names, amounts, units, negation, and technical language before delivery.

## Complete command reference

### Global options

```text
subtitle --help
subtitle --version
subtitle COMMAND --help
```

`-h` and `--help` are available globally and on every subcommand. Global `--version` prints the installed package version.

### `run`

```text
subtitle run INPUT [shared options] [recognition options]
```

`INPUT` is a video or audio path. Put paths containing spaces inside quotes.

### Shared options for `run` and `translate`

| Option | Default | Meaning |
| --- | --- | --- |
| `-o DIR`, `--output DIR` | `<name>.subtitles` in the current directory | Delivery folder: subtitles plus the linked video |
| `--process DIR` | `<output>.process` | Process folder: QA JSON, status and caches |
| `--name STEM` | Input filename stem | Output filename stem; cannot contain a directory path |
| `--format LIST` | `srt` | Comma-separated lowercase `srt,vtt,txt`; repeated entries are deduplicated |
| `--also CODE` | None | Add a language; repeat for multiple extra tracks |
| `--config PATH` | Default user configuration path | Translation TOML file |
| `--context TEXT` | Empty | Short list of recording-specific names and terms |

### Recognition options for `run`

| Option | Default | Meaning |
| --- | --- | --- |
| `--source CODE` | `auto` | Spoken language; `auto` or one of the ten codes below |
| `--asr-model ID_OR_DIR` | `Qwen/Qwen3-ASR-1.7B` | Hugging Face model ID or local model directory |
| `--aligner ID_OR_DIR` | `Qwen/Qwen3-ForcedAligner-0.6B` | Hugging Face aligner ID or local directory |
| `--audio-track N` | `0` | Zero-based audio-stream index; must be nonnegative |
| `--duration SECONDS` | Entire media | Positive finite duration; process the first N seconds |
| `--replace OLD=NEW` | None | Known ASR spelling correction; repeatable, with nonempty values |
| `--offline` | Off | Require locally available ASR and aligner weights |
| `--original-only` | Off | Skip translation configuration and export only the source track |

`--duration` has no start-offset companion. For a middle excerpt, create a separate media clip first and treat its time zero as the subtitle time origin.

### `translate`

```text
subtitle translate INPUT --source CODE [shared options]
```

`INPUT` is a UTF-8 `.srt` or `.vtt` file. `--source` is required and accepts a language code, without `auto`. All shared options above apply. Recognition-only options such as `--offline`, `--duration`, `--replace`, and `--original-only` do not apply.

When `--name` is omitted, a final source-language suffix is removed from the input stem: `episode.en.srt --source en` produces the stem `episode`. The file `episode.draft.en.srt` becomes `episode.draft`. An explicit `--name` wins.

### `make`

```text
subtitle make INPUT [--source CODE] [--config PATH] [--context TEXT]
                    [--format LIST] [--also CODE] [--offline] [--force]
                    [--asr-model ID_OR_DIR] [--aligner ID_OR_DIR]
                    [--audio-track N] [--extract-workers N]
                    [--video-mode link|copy|none] [--process DIR]
```

`make` is also available as the shorthand `subtitle INPUT`. It plans one file or a recursively discovered folder, routes each item to `translate` when a usable subtitle exists or `run` for media, and processes jobs in path order. Shared options match `run` and `translate`; `--force` ignores completed pairs, and `--extract-workers` sets the size of the parallel audio prefetch pool (`0`-`8`; `0` disables prefetch, default depends on the CPU count). Only one ASR/translation job runs at a time; extraction of the next few media files runs ahead of it in low-priority FFmpeg workers. Results go straight into a clean delivery folder (hard-linked video plus same-stem subtitles) while QA, status, and caches go to `<delivery-name>.process` next to it. `--video-mode` defaults to `link` and accepts `copy` or `none`; `move` is not supported so a failed batch never leaves source videos relocated.

### `deliver`

```text
subtitle deliver PROJECT [-o DIR] [--process DIR] [--relocate]
                         [--video-mode link|copy|move|none]
```

`PROJECT` is a project folder from an older version (0.7 and earlier) that stores subtitles and JSON in per-title folders. New `make`/`run`/`translate` runs already produce a clean delivery folder, so `deliver` is normally unnecessary; use it to organize old projects, rebuild a delivery folder, or move source videos into the delivery folder. It puts each video and its language-tagged subtitles under one stem in one folder (`Lesson One.mp4`, `Lesson One.en.srt`, `Lesson One.zh.srt`), which VLC, IINA, mpv, Plex, and Jellyfin load automatically and offer as two tracks. `-o/--output` sets the delivery folder; without it, a sibling `<name>.delivery` folder is used (the `.subtitles` suffix is dropped). `--process DIR` is the current name for the process folder (`--meta` remains an alias).

`--video-mode` controls how source videos enter the delivery folder:

| Mode | Behavior |
| --- | --- |
| `link` (default) | Hard-link the source video into the delivery folder: no extra disk space, original stays in place. Falls back to a symbolic link when hard links are unavailable |
| `copy` | Copy the source video; the original stays in place |
| `move` | Move the source video into the delivery folder; refuses to overwrite a different existing file |
| `none` | Place no video; deliver subtitles only |

By default the project folder is not modified: subtitles are copied to the delivery folder, project subtitles and JSON files stay where they are, and the actions are recorded in `delivery.json` at the project root. With `--relocate`, subtitles move out of the project and emptied folders are removed. With `--process DIR` as well, every title's `*.qa.json`, `*.source.json`, `status.json`, and `.state/`, plus the project-level `batch-status.json`, `batch-report.md`, logs, and `delivery.json`, move into the process folder, and the emptied project folder is removed. `--process` requires `--relocate` and must not overlap the project or delivery folder.

Video sources are read from the first entry of `<name>.source.json` (a media path), falling back to the task's `input` in `batch-status.json`. Nested input folders are preserved as matching subfolders in the delivery folder. Colliding destination paths, a delivery folder inside the project, or a `--process` folder overlapping the project or delivery folder are rejected. A folder that already contains only videos and subtitles reports `Nothing to deliver`. If a source video is missing, its subtitles are still delivered but the title is counted as failed, the command exits `1`, and `delivery.json` lists the problem under `failures`. Repeated runs are idempotent: existing hard links, copied videos, and moved videos are detected and kept.

```sh
# Turn an old project into a delivery folder and a process folder (source videos stay put)
subtitle deliver "old.subtitles" -o "library" --process "library.process" --relocate

# Move original videos into the delivery folder and remove emptied project/source folders
subtitle deliver "old.subtitles" -o "library" --process "library.process" \
  --video-mode move --relocate

# Build a delivery folder only, without touching the old project
subtitle deliver "old.subtitles" -o "library"
```

### `convert`

```text
subtitle convert INPUT OUTPUT
```

Input is UTF-8 SRT or WebVTT. The output extension chooses `.srt`, `.vtt`, or `.txt`. Conversion preserves subtitle timing for SRT/VTT. Text output has one line per cue with its internal line breaks joined, without timestamps. Conversion does not translate or recognize speech. Input and output must resolve to different files.

```sh
uv run --no-sync subtitle convert examples/sample.en.srt output/sample.en.vtt
uv run --no-sync subtitle convert examples/sample.zh.srt output/sample.zh.txt
```

### `check`

```text
subtitle check TRACK [TRACK ...]
```

Each track must be valid UTF-8 SRT or WebVTT. The command rejects empty cues, invalid or nonpositive time ranges, out-of-order cues, and overlaps. When given several tracks, their complete ordered `(start, end)` lists must match exactly, including cue count.

```sh
uv run --no-sync subtitle check examples/sample.en.srt examples/sample.zh.srt
```

The command prints one JSON object per track on stdout:

```json
{"file": "examples/sample.en.srt", "cues": 2, "layout": 0, "fast": 0, "brief": 0}
```

The numbers are cue counts, with these fixed warning rules:

| Field | Cue is counted when |
| --- | --- |
| `layout` | More than two lines, a line over 42 display columns, or display duration over 6,500 ms |
| `fast` | Total text width exceeds 24 display columns per second |
| `brief` | Display duration is under 830 ms |

A full-width Han character normally uses two display columns. A cue can appear in several categories. **These three fields are warnings and do not cause a nonzero exit code.** Invalid timing or different timelines do. Wait for the command's final exit status: an earlier track may print successfully before a later track fails.

For a strict delivery specification, open Studio's **Quality check** and select a delivery profile. Custom profiles and export gating are browser features; `check` does not accept a profile or strictness option.

### `languages`

```sh
uv run --no-sync subtitle languages
```

Prints tab-separated codes and English names:

| Code | Language | Code | Language |
| --- | --- | --- | --- |
| `zh` | Chinese | `en` | English |
| `ja` | Japanese | `ko` | Korean |
| `es` | Spanish | `fr` | French |
| `de` | German | `it` | Italian |
| `pt` | Portuguese | `ru` | Russian |

These codes apply to `--source` and `--also`. Chinese recognition and translated Chinese use Simplified Chinese. An existing Chinese source subtitle retains its supplied text. Recognition and translation quality depends on the recording and model; check the actual material before scaling a workflow to another language.

### `studio`

```text
subtitle studio [--media PATH] [--en PATH --zh PATH]
                [--alignment PATH] [--title TEXT] [--port NUMBER]
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--media PATH` | None | Browser-playable video or audio loaded by the local server |
| `--en PATH` | None | English UTF-8 SRT or VTT |
| `--zh PATH` | None | Chinese UTF-8 SRT or VTT |
| `--alignment PATH` | None | Matching local ASR `transcript.json` for word timing |
| `--title TEXT` | Editor default | Project title |
| `--port NUMBER` | `8765` | Port from `1` to `65535` |

Supply both `--en` and `--zh`, or neither. The supplied pair must have identical cue times. With neither, use **Open files** in the editor.

```sh
uv run --no-sync subtitle studio \
  --media "videos/interview-preview.mp4" \
  --en output/interview/interview.en.srt \
  --zh output/interview/interview.zh.srt \
  --title "Interview — English / Chinese" --port 8765
```

Open **http://127.0.0.1:8765**. The service binds to the loopback address; use `127.0.0.1` and the chosen port. Keep the terminal running and stop it with **Ctrl+C**. To enable selectable source words, append `--alignment output/interview/.state/asr/<job>/transcript.json`, substituting the actual cache directory. Use the transcript for the same recording, duration, and time origin.

Server-loaded media enables FFmpeg waveform and frame analysis. If your MKV or codec does not play in the browser, create an H.264/AAC preview with the same timeline:

```sh
ffmpeg -nostdin -i "videos/interview.mkv" \
  -c:v libx264 -crf 23 -preset fast -c:a aac \
  -movflags +faststart "videos/interview-preview.mp4"
```

Inside Studio, edit the two tracks on a shared timeline, split or preview a merge, undo/redo, choose **Below video** for unobstructed playback, and resolve items in **Quality check**. **Export** produces a paired subtitle ZIP. A portable project copy retains captions, glossary, profile, comments, and review versions; media remains a separate file. Reopen that JSON using **Open files → Open project copy**. The CLI does not accept project JSON as `translate` input.

## Output files and resumption

With `--name interview --format srt,vtt -o output/interview`, an English recording creates a delivery folder and a process folder:

```text
output/interview/                 # delivery folder: media + subtitles only, ready to play
  interview.mp4                   # hard link to the source video (translate has no video)
  interview.en.srt
  interview.zh.srt
  interview.en.vtt
  interview.zh.vtt
output/interview.process/         # process folder: JSON, status and caches
  interview.qa.json
  .state/
    lock
    audio/<key>.wav
    asr/<job>/transcript.json
    asr/<job>/0001.json
    translations/<batch>.json
```

`make` jobs also write `status.json` in the process folder. Folder runs place `batch-status.json` in the process root, with live counts (`complete`, `failed`, `running`, `pending`, `interrupted`), per-job entries (`state`, `started`, `finished`, `seconds`, `cues`, `video`, `stage`, `value`, `total`, `unit`, `error` when failed, plus `output` delivery and `process` folder paths), and failure messages; next to it is `batch-report.md` (Markdown review table). Each title's QA report, source stamp, `status.json`, and `.state/` live under `<process>/<relative-path>/<name>/`. `audio/<key>.wav` is temporary prefetched audio, reused during extraction and ASR and removed after the transcript completes; it is kept after an interruption so a rerun does not extract again.

The state layout is an implementation detail; keep the whole directory for resumption. Existing-subtitle jobs use translation state without an ASR transcript. A Spanish source also creates `interview.es.srt` and `.vtt`; each `--also` language adds files in every requested format. Plain text uses the same `<name>.<language>.txt` convention.

`*.qa.json` contains the source language, number of cues per track, media duration when available, and one-based cue numbers for `layout`, `fast`, and `brief` warnings in each track. It also records source spelling replacements, the count of removed untimed context-echo words, and `untranslated` cues (source text kept when a single cue kept failing validation; rerun retries them). This report is separate from Studio's delivery-profile report.

Before cutting cues, layout handles a few anomalous alignments: repeated words collapsed onto one timestamp are respread over their available span, and a single token wider than two lines is split into timed sub-words. Mixed-script text may wrap between wide characters; only an unspaced overlong token uses a character-level fallback, while ordinary spaced prose still wraps at word boundaries. If a legal cue still cannot be laid out, the job reports the time position.

Rerun the same command with the same output directory to reuse completed ASR chunks and translation batches. A completed recognition transcript is reused when its job signature matches. The signature includes the resolved media path, size and modification time, source choice, model/aligner, context, audio track, and duration. Changing those can start a new ASR job. A new output directory has a new state directory. Translation caches depend on the actual cue payload, context, target, endpoint, model, and prompt settings. Folder runs also skip jobs whose source stamp and matching timecodes are complete and retry jobs whose `status.json` is `failed` or `interrupted`; the prefetched audio cache is keyed by media identity, audio track, and duration.

Changing `--format` can reuse recognition. Changing `--replace` keeps the raw recognition cache but can change segmentation and trigger new translation batches. Changing the endpoint or model does not reuse another model's translation results. Do not remove `.state` until you no longer need resumption or word-timing provenance. Hugging Face model weights normally live separately under `~/.cache/huggingface/hub`.

Existing output files of the same name are replaced on a successful rerun without a confirmation prompt. Use a new directory or `--name` to keep a previous revision. Each file is written atomically; the complete group is not a single filesystem transaction. Generated subtitle paths are printed to stdout; progress and diagnostics go to stderr.

`make`/`run`/`translate` already deliver to a playback folder by default, using the player and media-server convention (`<stem>.<language>.<format>`, such as `interview.en.srt` and `interview.zh.srt`), so `interview.mp4` in the same folder loads both tracks automatically; `--process` moves JSON, status, and caches elsewhere, and `--video-mode none` delivers subtitles only.

`deliver` (for old projects and moving source videos) writes `delivery.json` to the project root (or the process folder with `--process`), recording each title's video source, how the video was handled (`linked`, `symlinked`, `copied`, `moved`, `in place`, `not placed`, and so on), delivered subtitle files, failures, and whether the project folder was removed.

## Embedded subtitles

For a video with an existing text subtitle stream, inspect and extract it using FFmpeg, then translate that file:

```sh
mkdir -p output

ffprobe -v error -select_streams s \
  -show_entries stream=index,codec_name:stream_tags=language,title \
  -of json "videos/episode.mkv"

ffmpeg -nostdin -i "videos/episode.mkv" \
  -map 0:s:0 -c:s srt "output/episode.en.srt"

uv run --no-sync subtitle translate output/episode.en.srt \
  --source en -o output/episode-translated
```

Create the extraction output directory first if necessary. `0:s:0` selects the first subtitle stream, using a zero-based subtitle-stream index; it is not the absolute `stream.index` displayed by ffprobe. Select the intended language. Bitmap subtitle streams such as PGS or VobSub require an OCR workflow outside this CLI. There is no built-in extraction or OCR flag.

## Exit status and troubleshooting

| Exit status | Meaning |
| --- | --- |
| `0` | Successful command, including `check` with layout warnings |
| `1` | Input, timing, model, translation, file, or subprocess failure |
| `2` | Command-line usage error, such as an unknown option |
| `130` | An interrupted processing command; completed cached work remains |

Stopping Studio with Ctrl+C is a normal server shutdown. Keep return codes when integrating processing jobs into scripts.

| Symptom | Next action |
| --- | --- |
| “Configure [llm] base_url and model” | Configure TOML or environment variables, or choose `run --original-only` for source transcription |
| “Cannot lay out speech near Ns” | Update to the latest release. Older builds failed when a noisy ASR token could not wrap; current layout splits overlong tokens and respreads collapsed timings. Rerun into the same output directory to reuse the cached transcript |
| Cached-model error with `--offline` | Provide complete local model directories or run once with model downloads permitted |
| “Local ASR could not initialize” / “No Metal device” | Check GPU access and the MLX runtime; sandboxed or headless sessions may not expose a Metal device. Reinstalling weights will not grant GPU access |
| Translation HTTP or connection error | The message names the request URL, model, and config origin (file or environment override); verify endpoint, authentication, and network, then rerun into the same output directory |
| Endpoint rejects JSON mode or thinking options | Set `json_mode = false` if needed; omit `qwen_thinking` unless the endpoint supports it |
| Translation reply unparsable or a cue stays too long | Smart quotes used as JSON string delimiters are repaired automatically, and repeatedly failing batches are split into smaller ones; split results are cached, so rerun into the same output directory to reuse them |
| Wrong speech language on a short clip | Rerun with the real `--source` |
| “Could not detect the spoken language” | The model returned text without a usable language tag on every chunk (common with music-only or heavily mixed audio). Rerun with an explicit `--source`; single chunks missing the tag are now retried automatically once a later chunk reveals the language |
| Audio stream selection fails | Inspect with `ffprobe`; use a valid zero-based `--audio-track` |
| “Another run is writing” | Let the existing job finish or use a different output directory; do not delete its lock during a run |
| Some folder jobs failed | Inspect `<process>/batch-status.json` and each failed job's `status.json`, fix the cause, then rerun the same command; completed jobs are skipped and failed jobs resume from cached transcripts and translation batches |
| The delivery folder has no video | Default `link` falls back to a symbolic link when hard links are unavailable; if the source video was deleted the job reports `video source not found` — restore it or use `--video-mode copy` |
| `deliver` reports `video source not found` | The source video was moved or deleted; restore it and rerun, or pass `--video-mode none` to deliver subtitles only |
| `deliver` reports `Delivery path collision` | Two titles map to the same delivery path; adjust `--name` or deliver in separate batches |
| `deliver` reports `Nothing to deliver` | The folder is already a clean delivery folder with only videos and subtitles; it needs no further organization |
| “Time ranges differ” or overlap validation fails | Correct the source timing or pair the matching files before continuing |
| Long subtitles pass `check` | Read the warning counts and review flagged cues; use Studio's profile checks before delivery |
| Browser video is blank | Create a browser-compatible preview and load it with `--media` |
| Port already in use | Start Studio with another `--port` and open its corresponding `127.0.0.1` URL |

For reusable agent workflows, see [the repository skill](../skills/subtitle-studio/SKILL.md), and for monitoring/tuning long runs see [Operating long batches](operations.md). The [English README](../README.md) and [Chinese README](../README.zh-CN.md) cover the visual editor and delivery workflow.
