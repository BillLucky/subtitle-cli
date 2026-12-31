# Contributing

Clone the repository and run `uv sync --locked`. The editor, subtitle conversion, and unit tests run without the MLX extra. Install `uv sync --locked --extra mlx` on Apple Silicon to work on speech recognition.

```sh
uv run --no-sync python -m unittest discover -s tests -v
node --check src/subtitle_cli/studio/app.js
```

For an editor change, open a small aligned SRT pair through `subtitle studio`. Check both exported tracks after editing and reloading. When working on timing, include an adjacent cue that shares a boundary.

For CLI changes, update both [English](docs/cli.md) and [Chinese](docs/cli.zh-CN.md) handbooks, affected [examples](examples/README.md), and the [local skill](skills/subtitle-studio/SKILL.md). For scheduler, cache, resumption, or status-file changes, also update the [architecture notes](docs/architecture.md), their [Chinese version](docs/architecture.zh-CN.md), and the [operations notes](docs/operations.md) / [中文运维笔记](docs/operations.zh-CN.md). Keep the version in `pyproject.toml` and `uv.lock` aligned; `subtitle --version` reads the installed package metadata, so sync the environment after a version change (`uv sync --locked --extra mlx` on Apple Silicon). The skill calls the CLI directly rather than duplicating its logic.

## Issue labels

| Label | Use it for |
| --- | --- |
| `area: studio` | Browser editor, playback, waveforms, and editing controls |
| `area: transcription` | Speech recognition, audio extraction, and word alignment |
| `area: translation` | LLM configuration, terminology, and translation quality |
| `area: formats` | SRT/WebVTT imports, synchronized exports, and timecodes |
| `needs repro` | Reports that need sample cues or reproduction steps |
| `good first issue` | Small, well-scoped changes suitable for new contributors |

For a bug report, include the version, operating system, browser or CLI command, and the shortest sequence that reproduces it. For subtitle issues, attach a short shareable excerpt and identify the affected cue. Redact local paths and credentials from logs.

By contributing, you agree that your contributions are licensed under the Apache License, Version 2.0.
