# Changelog

## 0.8.0 — 2027-01-02

- **One command, clean results by default.** `subtitle .`, `subtitle video.mp4`, `subtitle make`, `subtitle run` and `subtitle translate` now write a clean delivery folder (subtitles plus a hard-linked video with the same stem, ready for players) and a sibling `<delivery>.process` folder holding QA JSON, source stamps, status files, batch reports and `.state/` caches. No second `deliver` command or flags are needed.
- `-o DIR` chooses the delivery folder; the new `--process DIR` chooses the process folder. `--video-mode link|copy|none` on `make`/`run` (default `link`, hard link with symlink fallback; originals are never moved).
- Projects from 0.7 and earlier are upgraded automatically in place the next time `subtitle .` runs: subtitles move beside a linked video, metadata moves to the process folder, and completed jobs resume without reprocessing. `subtitle deliver` remains for explicit organization and for `--video-mode move`; its process flag is now `--process` (`--meta` is still accepted), and it refuses folders that are already clean.
- Friendlier `--help`: the top-level help starts with the one-command quick start and the default output layout; every command help ends with concrete examples (`subtitle --help`, `subtitle make --help`), and running `subtitle` without arguments prints the help. All `make`/`run`/`translate` options gained descriptions.
- `batch-status.json` job entries and `status.json` now record both `output` (delivery) and `process` folders plus the video action; the batch summary also stores `output` and `process` roots. `batch-report.md` and `batch-status.json` live in the process folder.
- Tests: 84 passing, including default delivery/process separation, video linking for `run`, friendly help pages, auto-upgrade of a legacy project on resume, and rejected overlapping folders.

## 0.7.0 — 2027-01-02

- Added `subtitle deliver PROJECT [-o DIR]`: builds a clean playback folder that pairs each video with its subtitles using the player/media-server convention (`Name.mp4`, `Name.en.srt`, `Name.zh.srt` in one folder), so VLC, IINA, mpv, Plex, and Jellyfin pick up both tracks automatically. Subtitles are copied by default and existing project files stay in place.
- `--video-mode link|copy|move|none` chooses how source videos enter the delivery folder. `link` (default) creates a hard link next to the subtitles and falls back to a symbolic link when hard links are unavailable, so the original video is never moved and no extra disk space is used. `copy` duplicates, `move` relocates the original, and `none` delivers subtitles only.
- `--relocate` moves subtitles out of the project folder, and `--meta DIR` additionally moves every JSON report, status file, log, and `.state` cache into a separate process-information folder, removing the emptied project folder. The result is two clean folders: deliverables and process records. Each run writes `delivery.json` listing every action and any failures.
- `subtitle make ... --deliver DIR [--video-mode MODE]` runs the same delivery step at the end of a folder batch, so production needs one command. It only links, copies, or skips videos; moving sources is left to the standalone command after the batch finishes.
- Added 13 tests covering hard links, symlink fallback, copy/move/none modes, two-folder relocation, metadata separation, nested folders, missing sources, folder validation, the CLI command, and `make --deliver` (79 tests total).

## 0.6.0 — 2026-12-31

- Progress lines on stderr now start with a local `[HH:MM:SS]` timestamp, so a long unattended log shows exactly when each stage started and finished.
- While a job runs, its `status.json` and the batch roll-up carry `stage` (`extract`, `asr`, `segment`, `translate`), `value`, `total`, and `unit` (seconds or cues) for the current step; a `SIGTERM` stop is recorded as `interrupted` just like Ctrl+C.
- Folder runs now also write `<output>/batch-report.md`: a Markdown table with per-job state, duration, cue count, reading-speed/short-cue counts for both tracks, untranslated cues, and errors.
- Short cues now use all silence before the next cue (up to the reading-time target) instead of extending by at most 450 ms; this reduced `brief` flags without moving speech or overlapping cues.
- A single cue that keeps failing translation validation now keeps its source text, is listed in `<name>.qa.json` under `untranslated`, logs a warning, and lets the job finish; the fallback is not cached, so rerunning retries it. Connection failures still fail the job so a dead endpoint never yields an all-source subtitle silently.
- Tests: 66 passing, including stage progress, Markdown report, translation fallback and full-gap cue extension.

## 0.5.2 — 2026-12-31

- `batch-status.json` is now rewritten atomically after the plan and after every job transition (running, complete, failed, interrupted), so progress stays accurate while a batch runs and after a kill. It adds a `running` count and per-job `started`, `finished`, `seconds`, `cues`, and `error` fields; `<job>/status.json` carries the same timing and cue fields.
- The plan logs `Output: <root>`, and each finished job logs a completion line such as `[i/N] Complete: <file> (547 cues, 16m48s)` so per-job duration and the remaining estimate are visible from the log alone.
- Non-transient LLM errors now name the request URL, model, and configuration origin (config path plus any `SUBTITLE_LLM_*` overrides) without echoing credentials, making 403/404 failures point at the effective endpoint.
- Added bilingual operations notes (`docs/operations.md`, `docs/operations.zh-CN.md`) with monitoring snippets, concurrency tuning advice, a pre-flight checklist, and lessons from the 28-video field run: ambiguous gateway 403 diagnosis, ASR language-tag deferral, live batch status, an external supervisor for crashes, and measured throughput.
- Added tests for live batch status with timing/cue fields, duration formatting, config origin tracking, and LLM HTTP error diagnostics (61 tests total).

## 0.5.1 — 2026-12-31

- Fixed ASR aborting a whole media job when a chunk reply contained speech text but no language tag (`Unsupported detected language: .`). Qwen3-ASR sometimes omits `<|lang:…|>` on the opening chunk; such chunks are now deferred until a later chunk reveals the language, then retried with that language forced so they get word timestamps and are cached as usual.
- If no chunk yields a supported language, the job now stops with a clear `Could not detect the spoken language … Use --source CODE` message instead of a blank language error. `run`, `translate`, `make` and `subtitle INPUT` keep their previous options and cache keys, so existing caches and commands remain compatible.
- Added ASR tests for deferred language resolution, all-undetected failure guidance, and forced-language retries without word timestamps (57 tests total). Documented the behavior in both architecture notes and troubleshooting tables.

## 0.5.0 — 2026-12-31

- Added a resource-aware two-lane scheduler for folder jobs. A bounded pool of low-priority FFmpeg workers prefetches 16 kHz mono audio for upcoming media files in parallel (default `max(2, min(4, CPU count // 4))`, configurable with `--extract-workers`, `0` disables), while ASR and translation stay in one serial heavy lane so the shared GPU/Metal memory is not oversubscribed.
- Added a reusable audio cache at `.state/audio/<key>.wav`. Prefetched audio is reused by recognition and deleted after a transcript completes; an interrupted run keeps it so the next run does not extract again.
- Folder runs now isolate failures: a failed job is recorded in its `<name>/status.json`, remaining files continue, and the batch ends with a summary in `<output>/batch-status.json` and exit code `1`. Rerunning the same command skips completed pairs and retries failed or interrupted jobs from cached ASR chunks and translation batches.
- Added a batch plan line and resume list so long folder runs show completed, pending, and previously failed jobs up front.
- Added bilingual architecture and technical notes (`docs/architecture.md`, `docs/architecture.zh-CN.md`) covering modules, scheduling, cache keys, and failure handling, and refreshed the READMEs and CLI handbooks.
- Added tests for failure isolation/resume, audio prefetch readiness, and audio extraction caching (53 tests total).

## 0.4.1 — 2026-12-23

- Licensed the project under Apache License 2.0 and added the `LICENSE` file.
- Hardened cue layout for noisy ASR output. Mixed-script text can wrap between wide characters even when the transcript language label differs, and a single token wider than two subtitle lines is split into timed sub-words. Only an unspaced overlong token uses a character-level wrap fallback, while normal spaced prose still wraps at word boundaries.
- Respread collapsed repeated ASR timestamps over their available span so cues stay ordered and non-overlapping, while leaving valid single-cue timing untouched.
- Translation now repairs local-model replies that use smart quotes as JSON string delimiters. When a failing batch is split recursively, each successful split is written back to its parent batch cache so a resumed run reuses it instead of retrying the same group.
- Added regression tests for mixed-script wrapping, overlong tokens, collapsed timing, smart-quote replies, and split-batch cache reuse.
- Refreshed the English and Chinese READMEs around the current workflow: global `subtitle` command, folder batches, resumable jobs, local translation endpoints, Studio delivery checks, and troubleshooting. Documented the `Cannot lay out speech` failure in both CLI handbooks.

## 0.4.0 — 2026-12-09

- Added `subtitle INPUT` and `subtitle make INPUT` for automatic, sequential processing of one file or a folder. Matching language-marked SRT/VTT files are preferred over retranscribing their media.
- Added `scripts/install_global.py` to link the project CLI into `~/.local/bin` without replacing an existing command.
- Added a source stamp and paired timecode check so completed automatic jobs can be skipped on a rerun. `--force` regenerates a delivery.
- Documented the short command in both handbooks, the READMEs, and the local `subtitle-studio` skill.

The generated subtitle files and source videos remain local data and are not part of the Git release. Automatic translation still requires a configured Chat Completions endpoint. Validate ASR terminology and QA warnings before editorial delivery.
