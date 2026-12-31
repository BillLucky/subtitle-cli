# Local subtitle skill

[English CLI handbook](cli.md) · [中文 CLI 手册](cli.zh-CN.md) · [Skill source](../skills/subtitle-studio/SKILL.md)

`subtitle-studio` packages the subtitle workflow for Codex: inspect the selected files, reuse suitable subtitles or transcribe the audio, translate, review, and deliver separate synchronized English and Chinese SRT files. Source and additional target languages are supported by the same CLI. The skill does not contain a second transcription or translation implementation.

## Install

From the repository root, prepare the CLI:

```sh
uv sync --locked
# On Apple Silicon, add local speech recognition:
uv sync --locked --extra mlx
```

Install the terminal command once with `python3 scripts/install_global.py`. It links this checkout's `subtitle` executable into `~/.local/bin`, without replacing another command. With that directory on `PATH`, `subtitle video.mp4` and `subtitle /path/to/folder` work from any directory. The explicit form is `subtitle make INPUT`; detailed routing is in the CLI handbook.

Link the tracked skill into Codex's local skill directory:

```sh
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
skill_target="${CODEX_HOME:-$HOME/.codex}/skills/subtitle-studio"
if [ ! -e "$skill_target" ] && [ ! -L "$skill_target" ]; then
  ln -s -n "$PWD/skills/subtitle-studio" "$skill_target"
else
  printf 'Already installed; inspect before changing: %s\n' "$skill_target" >&2
fi
```

The command leaves an existing installation unchanged. If that path already exists, inspect it before changing it. The symlink keeps the installed skill, CLI, and documentation on the same checkout. Keep the checkout in place; moving it requires updating the link. In a new Codex session, invoke `$subtitle-studio` or describe a subtitle task.

The canonical files are:

| File | Purpose |
| --- | --- |
| `skills/subtitle-studio/SKILL.md` | Workflow, input routing, and delivery checks |
| `skills/subtitle-studio/agents/openai.yaml` | Discoverable name and invocation example |
| `skills/subtitle-studio/scripts/subtitle.py` | CLI runner that preserves the caller's working directory |
| `docs/cli.md` / `docs/cli.zh-CN.md` | Complete English and Chinese CLI references |
| `examples/` | Small subtitles and a credential-free configuration template |

## Invoke from any directory

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/subtitle-studio/scripts/subtitle.py" --version
python3 "${CODEX_HOME:-$HOME/.codex}/skills/subtitle-studio/scripts/subtitle.py" --help
```

Replace `--help` with any ordinary CLI arguments. Relative input and output paths refer to your current directory. The wrapper finds the checkout through its resolved script path and executes that checkout's `.venv/bin/subtitle`; it does not install dependencies, change directories, or rewrite flags. If you copy the skill instead of linking it, set `SUBTITLE_CLI_PROJECT` to the absolute checkout path and read the handbooks and examples under that checkout's `docs/` and `examples/`; the skill's relative documentation links assume a symlink installation. That override also lets you explicitly choose another checkout.

## Example requests

- “Use `$subtitle-studio` for these English videos. Produce separate English and Simplified Chinese SRT files, then list any timing or reading-speed issues.”
- “用 `$subtitle-studio` 处理这几段中文录音，保留中文原文并翻译成英文，每个文件单独输出两份 SRT。”
- “用 `$subtitle-studio` 翻译这份英文 SRT，保留原分句和时间码，同时生成中英 SRT 和 VTT。”
- “用 `$subtitle-studio` 处理这段日语视频，保留日语原轨并输出中英字幕，再增加法语。”
- “用 `$subtitle-studio` 检查这些视频有没有可用的内嵌文字字幕，提取后翻译；没有时再识别音轨。”

The last route uses FFprobe and FFmpeg as preprocessing tools; `subtitle` has no built-in extraction subcommand. Image-based subtitles require OCR or a new audio transcription. Different source languages across files are supported; automatic per-cue language switching within one recording is not guaranteed.

## Verify a delivery

Run `check` on the generated pair and inspect the reported warnings. An exit code of 0 confirms valid, matching timelines; it can still include layout, reading-speed, or duration warnings. Open Studio for long imported cues, translation review, and the team's delivery profile. `translate` preserves imported cue boundaries. `--offline` requires cached ASR models but does not disable translation requests; fully local source-only transcription uses `--offline --original-only`.

For runnable terminal commands, translation configuration, output names, scheduling behavior, and failure recovery, use the [CLI handbook](cli.md), the [architecture notes](architecture.md), and the [operations notes](operations.md). Folder runs prefetch upcoming audio in parallel on the CPU while keeping ASR and translation in one serial GPU lane; failed jobs are recorded in `status.json`, `batch-status.json` is refreshed live with timing and cue counts, and failed jobs are retried from cache on the next run. The skill reads the same handbooks rather than maintaining another flag list. Credentials and media stay outside the tracked skill.

## 中文安装提示

在仓库根目录完成 `uv sync --locked`；本地识别需要 Apple Silicon 和 `--extra mlx`。再执行上方的 `mkdir`、`ln -s`，新会话即可用 `$subtitle-studio`。技能通过符号链接与仓库同步维护，不会复制出一个容易过期的版本。

日常用法直接参考 [中文 CLI 手册](cli.zh-CN.md)。选择多个媒体时逐个处理、分别输出目录。默认交付 `.zh.srt` 与 `.en.srt`；原始语言为第三种语言时另保留原轨。纯原文转写是用户明确选择的例外。
