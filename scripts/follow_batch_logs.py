#!/usr/bin/env python3
"""Mirror a running subtitle batch into one live, tail-friendly log."""

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    if args.interval <= 0:
        parser.error("--interval must be positive")

    root = args.output.expanduser().resolve(strict=True)
    pid = int((root / "queue.pid").read_text().strip())
    jobs = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    paths = [root / "queue.log"] + [
        root / job["name"] / "process.log" for job in jobs
    ]
    offsets = {path: path.stat().st_size if path.exists() else 0 for path in paths}
    partial = {path: b"" for path in paths}
    with (root / "live.log").open("a", encoding="utf-8") as live:
        live.write(f"[{stamp()}] Following batch PID {pid}.\n")
        active = next(
            (
                job["name"]
                for job in jobs
                if (root / job["name"] / "status.json").exists()
                and json.loads(
                    (root / job["name"] / "status.json").read_text()
                ).get("state") == "running"
            ),
            None,
        )
        if active:
            process_log = root / active / "process.log"
            if process_log.exists():
                recent = process_log.read_text(encoding="utf-8").splitlines()[-1:]
                for line in recent:
                    live.write(f"[{stamp()}] {active}: {line}\n")
        live.flush()

        while True:
            for path in paths:
                if not path.exists():
                    continue
                size = path.stat().st_size
                if size < offsets[path]:
                    offsets[path] = 0
                    partial[path] = b""
                with path.open("rb") as source:
                    source.seek(offsets[path])
                    chunk = source.read()
                    offsets[path] = source.tell()
                if not chunk:
                    continue
                lines = (partial[path] + chunk).split(b"\n")
                partial[path] = lines.pop()
                label = "queue" if path.name == "queue.log" else path.parent.name
                for line in lines:
                    live.write(
                        f"[{stamp()}] {label}: "
                        f"{line.decode('utf-8', errors='replace')}\n"
                    )
            live.flush()
            if not running(pid):
                states = []
                for job in jobs:
                    status = root / job["name"] / "status.json"
                    value = (
                        json.loads(status.read_text()).get("state", "unknown")
                        if status.exists()
                        else "pending"
                    )
                    states.append(value)
                live.write(
                    f"[{stamp()}] Batch exited. "
                    f"Complete: {states.count('complete')}/{len(jobs)}.\n"
                )
                live.flush()
                return
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
