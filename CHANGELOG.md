# Changelog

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
