# Operating long batches — monitoring, tuning and lessons learned

This note collects operational practices from a real 28-video folder run (19.4 hours of
footage, mixed lengths from 14 minutes to 2 hours) and the failure modes encountered
along the way. It complements the [CLI handbook](cli.md) and the
[architecture notes](architecture.md).

## Start a long run safely

```sh
# Preview plan and make sure the endpoint answers before walking away.
cd "/path/to/videos"
subtitle . --offline --config /path/to/config.toml

# Detached, machine kept awake (macOS), output duplicated into a log file.
caffeinate -i nice -n 10 subtitle "/path/to/videos" \
  --config /path/to/config.toml --offline \
  > /path/to/batch.log 2>&1 &
```

`subtitle INPUT` is the same as `subtitle make INPUT`; both accept folders and single
files. The results go to `<input folder stem>.subtitles` beside the input — the delivery
folder with a hard-linked video and same-stem English/Chinese subtitles — while JSON,
status and caches go to `<input folder stem>.subtitles.process` next to it. `-o` and
`--process` override the delivery and process folders respectively. Every
`batch-status.json`, `status.json`, `batch-report.md` and `.state/` below lives in the
process folder.

Before leaving it alone:

1. The log starts with `Batch plan: N jobs, C complete, P to process`, `Output: <delivery>` and `Process: <process>`.
2. `batch-status.json` exists and is valid JSON as soon as the first job starts.
3. A 60-second preview (`subtitle run ... --duration 60`) has already confirmed the
   endpoint, model and translation style on that material.

## Watch progress without disturbing the run

Everything below is read-only and cheap.

```sh
tail -n 20 /path/to/batch.log

python3 - <<'EOF'
import json
s = json.load(open("/path/to/output.process/batch-status.json"))
print(s["updated"], f'{s["complete"]}/{s["total"]} complete',
      s["failed"], "failed", s["running"], "running", s["pending"], "pending")
for job in s["jobs"]:
    if job["state"] not in ("complete", "pending"):
        print(job["index"], job["state"], job["name"], job.get("error", ""))
EOF

cat "/path/to/output.process/<job name>/status.json"
```

- `batch-status.json` is rewritten atomically after every state change: plan created,
  job started, job completed or failed, job interrupted, and at the end of the run.
  A killed process leaves an accurate snapshot of what finished.
- Each job entry carries `state`, `started`, `finished`, `seconds` and `cues` when known,
  plus `stage`/`value`/`total`/`unit` while running, and `error` for failed or interrupted
  jobs. `status.json` inside the job folder holds the same fields for that job alone.
- `<process>/batch-report.md` is written at the end (and on interrupt): one row per job
  with duration, cue count, `fast`/`brief` counts per track, untranslated cues, and errors.
- Every log line starts with local `[HH:MM:SS]` time, and each finished job adds
  `[i/N] Complete: <file> (547 cues, 16m48s)`.
  Use the last few durations to estimate the rest; translation time scales with cue
  count, so a long video with sparse speech finishes much faster than its runtime.

## Resource and concurrency tuning

| Knob | Where | Default | When to change |
| --- | --- | --- | --- |
| Prefetch workers | `--extract-workers 0..8` | `max(2, min(4, CPU cores // 4))` | Raise on machines with spare CPU and fast disks; set `0` on battery or shared machines |
| Translation concurrency | `[llm] workers` (1..4) | `1` | Match the server: a local `mlx_lm.server` started with `--decode-concurrency 4` was stable at `workers = 4` on 48 GB unified memory |
| Offline ASR weights | `--offline` | off | Always for repeatable batches; download once interactively first |
| Rebuild finished pairs | `--force` | off | Only after changing model, config, or template; otherwise resume skips completed pairs |

Guidance from the field run:

- Audio prefetch is CPU/disk work and is safe to parallelise. ASR (MLX Metal) and a
  local LLM share unified memory, so keep recognition and translation in a single
  serial job lane. Do not launch two `subtitle` batches into the same output tree.
- Raising `[llm] workers` from 2 to 4 nearly doubled translation throughput on the
  9B local model (about 47 to 90 cues per minute) with no swap growth beyond ~3 GB of
  a 4 GB swap file and zero request errors. Back the value down if the endpoint queues
  or times out; `workers` above the server's decode concurrency only adds latency.
- Delete nothing under `.state/` while a batch might still need to resume. It holds
  ASR chunks, translation batches, prefetched audio, and the output lock.

## What the three state files mean

| File | Written when | Used for |
| --- | --- | --- |
| `<process>/batch-status.json` | After plan and every job transition | Live roll-up, failure list, exit-status context |
| `<process>/<job>/status.json` | When a job starts, finishes, fails, or is interrupted | Deciding what to retry on the next run |
| `<process>/<job>/<name>.qa.json` | End of a successful job | Editorial review of layout, speed and duration warnings |

Resume rules (same command, same output directory):

- Completed pairs are skipped after verifying the source stamp and identical cue
  timecodes across tracks.
- `failed`, `running` (left behind by a crash or kill), and `interrupted` jobs are
  retried. ASR chunks already written and translation batches already fetched are
  reused; a completed transcript makes the next attempt skip recognition entirely.
- `pending` jobs simply run when their turn comes. Prefetched audio kept by an
  interrupted run is reused rather than re-extracted.
- Exit codes: `0` all jobs complete, `1` at least one failure or configuration error,
  `130` interrupted by Ctrl+C or SIGINT. Reaching `0` is the only proof the whole folder
  is done.

## Lessons from the field run

### 1. An ambiguous HTTP 403 hid a misconfigured endpoint

The batch stopped mid-file with `LLM HTTP 403; check the configured endpoint, model
and key`. The configured default pointed at a remote gateway whose permission or tunnel
flapped, while a local `mlx_lm.server` on port 8001 was healthy. Environment variables
and config files overlap silently, which made the effective endpoint non-obvious.

Since 0.5.2 the error names the full request URL, the model and where the settings came
from, for example:

```text
LLM HTTP 403 from http://127.0.0.1:8001/v1/chat/completions (model mlx-community/Qwen3.5-9B-MLX-4bit, config /home/me/.config/subtitle-cli/config.toml); check the configured endpoint, model and key
```

Operational rule: make the effective configuration explicit with `--config`, confirm
the endpoint responds before a long batch (`curl <base_url>/models` or a 60-second
preview), and remember that `SUBTITLE_LLM_*` variables override the file.

### 2. Qwen3-ASR occasionally omits the language tag on the first chunk

Four videos failed identically with `Unsupported detected language: . Use --source to
override.` The model returned full speech text but no `<|lang:…|>` marker on the first
95-second chunk; later chunks of the same file reported English correctly. The old code
aborted the job immediately and never cached that chunk, so each rerun failed at the
same spot.

Since 0.5.1 such chunks are deferred, retried with the language learned from a later
chunk, aligned and cached; a job only stops when no chunk yields a supported language,
and the message then suggests `--source CODE`.

Operational rule: when a single job fails repeatedly at ASR chunk 1 with an empty
language, it is this bug — upgrade or pass `--source`, and rerun; finished chunks and
prefetched audio are reused.

### 3. "Batch finished" needs to be observable while it runs

The first version wrote `batch-status.json` only when the process exited. A resumed
run therefore showed a stale summary for hours (12 complete / 4 failed while 25 jobs
were already done), which is indistinguishable from a hung batch at a glance. Since
0.5.2 the summary is written on every transition and includes timestamps, per-job
seconds and cue counts, and the log prints a completion line per job.

Operational rule: trust `batch-status.json` only together with its `updated` field and
the `running` count; check job `status.json` files for anything not complete.

### 4. Process crashes and reboots need an external watchdog

Per-job failures are isolated inside the CLI, but a kill, crash, or reboot takes the
whole process down. In the field run an external supervisor polled
`batch-status.json`, and whenever the CLI was no longer running while
`complete < total`, it reran the same command from cache (with a cap on attempts and a
stop after two consecutive rounds without progress) and restarted the local LLM server
if port 8001 stopped answering. After four failed jobs were fixed, that supervisor
resumed the remaining 16 videos (11.3 hours of footage) in 5 h 40 min, about 2x
realtime, and exited on its own when `complete == total`.

Operational rule: for unattended runs, wrap the CLI in a small supervisor loop that
checks the exit code and `batch-status.json`, and keep the machine awake (`caffeinate`
on macOS). The CLI itself stays single-pass and deterministic; supervision is an
operational layer, not hidden retry magic.

### 5. Audio prefetch failures must never be fatal

Prefetch runs in background threads; a failed or skipped extraction (missing codec,
unreadable file) is logged as `Audio prefetch skipped: …` and the main lane tries
extraction again when the job starts, producing the real error in `status.json`.
Conversely, when `--extract-workers` is `0`, or audio/transcript caches already exist,
the prefetcher is bypassed without changing results.

### 6. Capacity planning from measured data

On a 48 GB Apple Silicon laptop with local ASR and a 4-bit 9B translation model:

- Recognition ran around 3x realtime (a 95-second chunk in 20–35 seconds).
- End-to-end folder throughput, recognition plus translation, settled near 2x realtime.
- The 4 longest jobs (63 to 122 minutes) dominated wall time; short 20-minute videos
  finished in 5–10 minutes each.
- Peak swap stayed around 3 GB; no job failed for memory or timeout in either the
  serial or the 4-worker translation configuration.

Estimate wall time as `footage hours / 2` for a similar setup and add margin for the
first job (model load) and for dense speech (more cues to translate).

## Pre-flight checklist for unattended batches

- [ ] A 60-second preview succeeded against the intended endpoint and config.
- [ ] `batch-status.json` appears in the chosen output process folder.
- [ ] Free disk space covers output subtitles plus `.state` caches; output stays
      outside the input folder.
- [ ] Machine is kept awake and the log is redirected to a file.
- [ ] A resume command is written down: the same `subtitle ...` command, same output.
- [ ] Optional supervisor loop and its log location are known.
