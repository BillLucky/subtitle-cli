#!/usr/bin/env python3
"""Run a manifest of media jobs sequentially with resumable per-file outputs."""

import argparse
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def read_manifest(path: Path) -> list[dict]:
    jobs = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("Manifest must be a nonempty JSON list")
    names = set()
    for job in jobs:
        if not isinstance(job, dict):
            raise ValueError("Each manifest item must be an object")
        for field in ("input", "name", "source"):
            if not isinstance(job.get(field), str) or not job[field]:
                raise ValueError(f"Each job needs a nonempty {field}")
        if (
            job["name"] in names
            or job["name"] in {".", ".."}
            or Path(job["name"]).name != job["name"]
        ):
            raise ValueError(f"Duplicate or unsafe name: {job['name']}")
        supported = {
            "auto", "zh", "en", "ja", "ko", "es", "fr", "de", "it", "pt", "ru"
        }
        if job["source"] not in supported:
            raise ValueError(f"Unsupported source: {job['source']}")
        if not Path(job["input"]).is_file():
            raise FileNotFoundError(job["input"])
        names.add(job["name"])
    return jobs


def run_command(command: list[str], log: Path) -> int:
    with log.open("a", encoding="utf-8") as output:
        output.write(f"\n$ {shlex.join(command)}\n")
        output.flush()
        process = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT)
        output.write(f"Exit: {process.returncode}\n")
        return process.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--runner",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "skills/subtitle-studio/scripts/subtitle.py",
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.attempts <= 5:
        parser.error("--attempts must be between 1 and 5")
    jobs = read_manifest(args.manifest)
    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    runner = args.runner.expanduser().resolve(strict=True)
    config = args.config.expanduser().resolve(strict=True) if args.config else None
    records = output / "commands.txt"
    with records.open("w", encoding="utf-8") as handle:
        handle.write("# Subtitle Studio sequential batch; one media job at a time.\n")
        handle.write(
            "# Translation endpoint/model come from SUBTITLE_LLM_* "
            "or private config.\n"
        )
        handle.write(
            "# Re-run the launcher with the same manifest and output "
            "to resume.\n\n"
        )
        for index, job in enumerate(jobs, 1):
            target = output / job["name"]
            command = [
                sys.executable, str(runner), "run", str(Path(job["input"]).resolve()),
                "--source", job["source"], "--name", job["name"],
                "--format", "srt", "-o", str(target),
            ]
            if args.offline:
                command.append("--offline")
            if config:
                command += ["--config", str(config)]
            handle.write(f"{index:02d}. {job['input']}\n")
            handle.write(shlex.join(command) + "\n\n")
    if args.dry_run:
        print(records)
        return 0

    for index, job in enumerate(jobs, 1):
        target = output / job["name"]
        en = target / f"{job['name']}.en.srt"
        zh = target / f"{job['name']}.zh.srt"
        check = [sys.executable, str(runner), "check", str(en), str(zh)]
        status = target / "status.json"
        if en.is_file() and zh.is_file():
            if subprocess.run(check, capture_output=True).returncode == 0:
                print(f"[{index}/{len(jobs)}] Already complete: {job['name']}", flush=True)
                continue
        target.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable, str(runner), "run", str(Path(job["input"]).resolve()),
            "--source", job["source"], "--name", job["name"],
            "--format", "srt", "-o", str(target),
        ]
        if args.offline:
            command.append("--offline")
        if config:
            command += ["--config", str(config)]
        print(f"[{index}/{len(jobs)}] Processing: {job['name']}", flush=True)
        started = {
            "state": "running",
            "started": datetime.now(timezone.utc).isoformat(),
            "input": job["input"],
        }
        status.write_text(
            json.dumps(started, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        for attempt in range(1, args.attempts + 1):
            print(f"  Attempt {attempt}/{args.attempts}", flush=True)
            code = run_command(command, target / "process.log")
            if code == 0:
                code = run_command(check, target / "process.log")
            if code == 0:
                break
        result = {
            "state": "complete" if code == 0 else "failed",
            "exit_code": code,
            "finished": datetime.now(timezone.utc).isoformat(),
            "input": job["input"],
            "attempts": attempt,
        }
        if code == 0:
            report = target / f"{job['name']}.qa.json"
            result["qa"] = json.loads(report.read_text(encoding="utf-8"))["tracks"]
        status.write_text(
            json.dumps(result, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        if code:
            print(
                f"Stopped at {job['name']}; inspect {target / 'process.log'}",
                file=sys.stderr,
            )
            return code
    print("All subtitle pairs are structurally valid.", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(2)
