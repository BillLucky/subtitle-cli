# Subtitle Studio

[English](README.md) · [简体中文](README.zh-CN.md) · [Releases](https://github.com/BillLucky/subtitle-cli/releases)

Generate synchronized English and Simplified Chinese subtitles, then review both tracks together in a local browser editor. The CLI also supports French, German, Italian, Japanese, Korean, Portuguese, Russian, and Spanish.

[CLI handbook](docs/cli.md) · [中文 CLI 手册](docs/cli.zh-CN.md) · [Runnable examples](examples/README.md) · [Local Codex skill](docs/skills.md)

For a short command available from any directory, run `python3 scripts/install_global.py` once after `uv sync --locked`. Then use `subtitle video.mp4` or `subtitle /path/to/videos`; the CLI processes folder inputs one file at a time and creates separate English and Chinese SRT files. It uses locally cached ASR weights with `--offline` and the configured translation endpoint. See the [automatic workflow](docs/cli.md#automatic-file-or-folder-workflow) for routing and output details.

![Subtitle Studio showing video playback, waveform, and paired caption editing](docs/images/studio.png)

## Open the editor

Install [uv](https://docs.astral.sh/uv/), clone the repository, and run:

```sh
git clone https://github.com/BillLucky/subtitle-cli.git
cd subtitle-cli
uv sync --locked
uv run --no-sync subtitle studio
```

Open [127.0.0.1:8765](http://127.0.0.1:8765) and choose **Open files**. Select English and Chinese UTF-8 SRT or WebVTT files with matching timecodes. Add a video or audio file to review the captions as it plays.

To preload files and render the audio waveform with FFmpeg:

```sh
uv run --no-sync subtitle studio \
  --media video.mp4 --en video.en.srt --zh video.zh.srt \
  --title "My video"
```

Use `--port 8766` to choose a different port. Use browser-compatible media such as H.264/AAC MP4, WebM, or MP3. If an MKV does not play in your browser, make a preview copy:

```sh
ffmpeg -i input.mkv -map 0:v:0 -map 0:a:0 \
  -vf 'scale=-2:480' -c:v libx264 -preset fast -crf 24 \
  -c:a aac -movflags +faststart preview.mp4
```

## Review and correct subtitles

- Click a cue to jump to it. Loop the selected cue to hear it again. Drag its edges on the timeline to adjust both tracks together. The 5-second zoom helps with fine adjustments.
- Edit either language or the shared timecodes. **Split** inserts a shared cut. **Merge…** previews the selected cue and its next chronological neighbor before merging both tracks. A merge can create a long cue that needs further editing.
- Use **Undo** or Cmd/Ctrl+Z outside a text field to undo an applied caption change. The last 40 caption changes are saved in the current browser with the draft.
- **Restore source…** is available when a merged cue still spans an exact range of original cues. It restores the original text and boundaries for that range. This works on older drafts with no saved undo history.
- On-screen previews show up to two lines per language. **Below video** moves captions outside the picture. The caption list and editor show the full text.
- **Needs attention** finds long lines, short cues, and fast reading speeds. **Glossary** stores project-specific spellings and terms, previews affected cues, and applies matching replacements to a chosen track. **Export** downloads both subtitle files in a ZIP.

[View the project glossary screenshot](docs/images/glossary.png).

Drafts and glossary entries are stored in the browser for that project. Reloading restores applied changes. Reattach media selected through the file picker after a reload. Export a copy to use the edited subtitles elsewhere.

## Check a delivery

Open **Quality check** to review measured line lengths, reading speeds, and durations by cue. Select an issue to jump to it, then press **N** or use **Next issue** to continue through the same filter. **Save report** downloads the measurements and issue list as JSON.

| Profile | Max lines per language | EN / ZH display columns per line | EN / ZH display columns per second | Display time |
| --- | --- | --- | --- | --- |
| Standard | 2 | 42 / 42 | 24 / 24 | 0.83–6.5 s |
| Studio | 2 | 42 / 32 | 20 / 18 | 1–6 s |

Standard blocks invalid timing and layout violations at export. It reports reading speed and duration as warnings. Studio also blocks export on reading speed and duration violations. A display column is a width unit. A full-width Han character normally occupies two columns. Use the receiving team's spec when preparing a delivery.

**Reflow** rearranges line breaks in the selected cue. **Reflow layouts…** plans the same fix across the file and previews it before applying. Cues that need more room remain available for review. **Split** suggests paired text boundaries with a shared timecode. Listen and adjust the suggested cut before applying. A merge proceeds only when the resulting text and timing fit the applicable limits. These edits share the same undo history.

## Work with an editor and a reviewer

- Open **Manage delivery profiles** from Quality check or Export. Set per-track column and reading-speed limits, duration bounds, and the minimum gap in milliseconds. Save a named profile for reuse or exchange it as JSON. Customer profiles block export on any failed limit.
- Open **Timing tools** on the timeline. When Studio starts with `--media`, analyze the video to step by its presentation frames and jump to candidate shot cuts. Choose a snap mode and drag a cue edge, or set In or Out from the playhead and apply the edit. Use `,` and `.` to step between analyzed frames. Check candidate cuts against the picture and dialogue.
- Add `--alignment /path/to/transcript.json` when launching Studio with the corresponding video to show selectable word timings from Local ASR. The transcript is normally in the export directory under `.state/asr/<job>/transcript.json`.
- In **Review**, the editor records a version and downloads its project JSON. A teammate opens it through **Open files → Open project copy**, attaches the same video, and records comments, a change request, or approval under a different reviewer name. The file carries captions, glossary, the selected profile, cue comments, and version history. Compare versions to see changes on both tracks.
- Approval requires a submitted version, resolved comments, and a passing delivery check. Edits to text, timing, glossary, or profile put the working copy back in Draft. The handoff is file-based. Names record review actions and are entered locally. Keep the media alongside your project file for teammates to attach separately.

## Generate a new pair

For every command and option, batch recipes, embedded subtitle extraction, and troubleshooting, see the [CLI handbook](docs/cli.md). Check your installed version with `uv run --no-sync subtitle --version`.

Speech recognition uses MLX on Apple Silicon. Install FFmpeg, then install the MLX dependencies:

```sh
uv sync --locked --extra mlx
uv run --no-sync subtitle run video.mkv --duration 60 -o output/preview
uv run --no-sync subtitle run video.mkv --format srt,vtt -o output/episode
```

The first command processes one minute. The second processes the whole recording. Local recognition uses Qwen3-ASR-1.7B and Qwen3-ForcedAligner-0.6B. Models are downloaded when needed and reused from the Hugging Face cache. Use `--offline` to require cached models, `--source en` to specify a language, or `--audio-track 1` to select the second audio track.

By default, the CLI produces English and Simplified Chinese tracks and preserves the original language as a third track when needed. Repeat `--also` to add target languages. Use `subtitle languages` for language codes. Use `--original-only` for local transcription without translation. Rerun the same command in the same output directory to resume completed recognition chunks and translation batches.

## Configure translation

Save a configuration to `~/.config/subtitle-cli/config.toml` or pass a different file with `--config`.

```toml
[llm]
base_url = "http://127.0.0.1:8000/v1"
model = "your-served-model-name"
# qwen_thinking = false
# json_mode = true
# workers = 2
```

Set the credentials through `SUBTITLE_LLM_API_KEY` if the server requires a key. `SUBTITLE_LLM_BASE_URL` and `SUBTITLE_LLM_MODEL` override the endpoint and model. Translation sends the transcript and nearby cues to the configured Chat Completions endpoint. Browser editing and export run locally without the translation service.

```sh
uv run --no-sync subtitle translate episode.en.srt --source en -o output/translation
uv run --no-sync subtitle convert episode.zh.srt episode.zh.vtt
uv run --no-sync subtitle check episode.en.srt episode.zh.srt
```

Use the paired SRT files as the learning and native language tracks in 100LS. Automated transcription and translation can still need human review. The CLI writes a `*.qa.json` report with display and reading-speed flags.

## Use the local skill

The repository includes a maintained [`subtitle-studio` skill](skills/subtitle-studio/SKILL.md). Install it into your local Codex skill directory using the [setup guide](docs/skills.md). It chooses between existing subtitles, embedded text subtitle tracks, and local speech recognition, then checks the paired output. The wrapper works outside the repository, so you can select media from any directory.

Example request: “Use `$subtitle-studio` to create separate English and Chinese SRT files for these videos, preserve any usable existing subtitles, and report cues that need review.”

## License

Licensed under the [Apache License, Version 2.0](LICENSE). You may use, modify, and distribute this project under its terms, including commercial use, provided copyright and license notices are preserved.

## Contribute

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests, and issue labels.
