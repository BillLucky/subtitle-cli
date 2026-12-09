# Changelog

## 0.4.0 — 2026-12-09

- Added `subtitle INPUT` and `subtitle make INPUT` for automatic, sequential processing of one file or a folder. Matching language-marked SRT/VTT files are preferred over retranscribing their media.
- Added `scripts/install_global.py` to link the project CLI into `~/.local/bin` without replacing an existing command.
- Added a source stamp and paired timecode check so completed automatic jobs can be skipped on a rerun. `--force` regenerates a delivery.
- Documented the short command in both handbooks, the READMEs, and the local `subtitle-studio` skill.

The generated subtitle files and source videos remain local data and are not part of the Git release. Automatic translation still requires a configured Chat Completions endpoint. Validate ASR terminology and QA warnings before editorial delivery.
