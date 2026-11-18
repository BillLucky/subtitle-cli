# Runnable examples

[English CLI handbook](../docs/cli.md) · [中文 CLI 手册](../docs/cli.zh-CN.md) · [Local skill](../docs/skills.md)

These short, authored subtitles share one timeline and contain no customer media. Run commands from the repository root after `uv sync --locked`.

| File | Use |
| --- | --- |
| `sample.en.srt` | English source subtitle input |
| `sample.zh.srt` | Matching Simplified Chinese track |
| `sample.es.srt` | Spanish source for third-language examples |
| `config.example.toml` | Chat Completions configuration template without credentials |

## Try without a model

```sh
uv run --no-sync subtitle --version
uv run --no-sync subtitle languages
uv run --no-sync subtitle check examples/sample.en.srt examples/sample.zh.srt
uv run --no-sync subtitle convert examples/sample.en.srt output/examples/sample.en.vtt
uv run --no-sync subtitle studio \
  --en examples/sample.en.srt --zh examples/sample.zh.srt \
  --title "Subtitle Studio sample"
```

Open <http://127.0.0.1:8765> to edit the pair. This example does not include media. Stop Studio with Ctrl+C before reusing the same port.

## Try translation with your endpoint

Copy `config.example.toml` to a private location and set its endpoint and served model ID. Set `SUBTITLE_LLM_API_KEY` in your environment if required. Pass the private config path to `--config`:

```sh
uv run --no-sync subtitle translate examples/sample.en.srt --source en \
  --config /path/to/private/config.toml -o output/examples/from-en --format srt,vtt
uv run --no-sync subtitle translate examples/sample.zh.srt --source zh \
  --config /path/to/private/config.toml -o output/examples/from-zh
uv run --no-sync subtitle translate examples/sample.es.srt --source es \
  --config /path/to/private/config.toml -o output/examples/from-es --also fr
```

The Spanish example preserves `.es.srt` and adds `.zh.srt`, `.en.srt`, and `.fr.srt`. These commands call your configured service. For media transcription, batch handling, embedded subtitles, and QA details, follow the handbooks.
